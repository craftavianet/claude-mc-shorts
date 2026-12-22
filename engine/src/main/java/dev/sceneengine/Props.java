package dev.sceneengine;

import com.google.gson.JsonObject;
import net.minecraft.server.MinecraftServer;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * In-world props: an item or block shown by an item_display entity, animated every tick (pop in with overshoot,
 * drop with a squash, rise, bob, spin, pop out), or landing and turning into a real block (a build that pops in).
 *
 * Each tick the server sends the display a new transformation with a one-tick interpolation, so the client draws
 * smooth eased curves at 20 Hz. Two Flashback rules shape this:
 * - a display that exists when the recording starts is frozen into the replay's first snapshot, so props are only
 *   summoned when they first appear (scene t >= 0, which is after the recording started);
 * - Flashback drops display data that hasn't changed for a while when it seeks, so a prop at rest re-sends its
 *   state every 5 ticks with a tiny change. (block_display doesn't render in replays: item_display is used for blocks too.)
 */
final class Props {
	/** {dx, dy, dz, sx, sy, sz, yawDeg} relative to the prop's resting pose. */
	static final double[] HIDDEN = {0, 0, 0, 0.0001, 0.0001, 0.0001, 0};

	static final class Prop {
		String id, item, block, text, follow, lastText, color = "white", inAnim = "pop", outAnim = "pop", idle = "", becomes, blend = "melt", sound;
		String blockModel;
		double[] pivot;   // rotation point, relative to the bottom centre (default: the middle of the prop)
		double[] at = {0, 0, 0};
		double size = 1, yaw = 0, height = -1;
		int inTicks = -1, outTicks = 8;
		boolean glint, glow, bright, brightSet, bold, settled;
		String rich;          // a full text component (JSON), e.g. several coloured lines for an item tooltip
		int background = 0;   // text background colour, ARGB (0 = none)
		String components;   // extra item components, e.g. {"minecraft:profile": {"texture": "sceneengine:entity/die"}}
		int interp = 2;   // ticks the client takes to glide to each new pose (2: rotations only glide in replays with 2+)
		int delay = 0;    // start_interpolation sent with each pose
		double[] scale = {1, 1, 1}, rot = {0, 0, 0}, offset = {0, 0, 0};   // base pose: per-axis scale, pitch/yaw/roll, offset
		final List<double[]> keys = new ArrayList<>();   // {u, ox, oy, oz, sx, sy, sz, pitch, yaw, roll}, u = ticks after it appears
		final Plan.When in = new Plan.When();
		Plan.When out;
		// runtime
		int inAt = -1, outAt = -1;
		boolean spawned, gone, landed;

		static Prop read(JsonObject o, int n) {
			Prop p = new Prop();
			p.id = o.has("id") ? o.get("id").getAsString() : "prop" + (n + 1);
			if (o.has("text") || o.has("rich")) {   // a floating label in the game's own font, always facing the camera
				p.text = o.has("text") ? o.get("text").getAsString() : "";
				if (o.has("rich")) p.rich = o.get("rich").toString();   // JSON text components are valid SNBT
				if (o.has("background")) {   // "#F0100010" (ARGB) or a plain int
					String bg = o.get("background").getAsString().replace("#", "");
					p.background = (int) Long.parseLong(bg, 16);
				}
				if (o.has("color")) p.color = o.get("color").getAsString();
				p.bold = o.has("bold") && o.get("bold").getAsBoolean();
			} else if (o.has("block")) {   // a block with its real 3D model, e.g. "lava_cauldron" or "furnace[lit=true]"
				p.block = o.get("block").getAsString();
				Object[] m = blockModel(p.block);
				p.blockModel = (String) m[0];
				p.rot = new double[]{p.rot[0] - (Integer) m[1], p.rot[1] - (Integer) m[2], p.rot[2]};   // the state's own turn (blockstate x/y)
			}
			else if (o.has("item")) p.item = Plan.typeId(o.get("item").getAsString());
			else throw new IllegalArgumentException("prop " + p.id + " needs \"item\" or \"block\"");
			if (o.has("pivot")) p.pivot = Plan.vec(o.get("pivot"));
			if (o.has("blend")) p.blend = o.get("blend").getAsString();
			if (o.has("at")) p.at = Plan.vec(o.get("at"));
			if (o.has("size")) p.size = o.get("size").getAsDouble();
			if (o.has("yaw")) p.yaw = o.get("yaw").getAsDouble();
			if (o.has("idle")) p.idle = o.get("idle").getAsString();
			if (o.has("becomes")) p.becomes = o.get("becomes").getAsString();
			if (o.has("sound")) p.sound = o.get("sound").getAsString();
			if (o.has("glint")) p.glint = o.get("glint").getAsBoolean();
			if (o.has("components")) {   // JSON is valid SNBT once the outer braces go
				String c = o.getAsJsonObject("components").toString();
				p.components = c.substring(1, c.length() - 1);
			}
			if (o.has("follow")) p.follow = o.get("follow").getAsString();   // ride along with "player", a label like "zombie#1", a type or "tag:x"
			if (o.has("glow")) p.glow = o.get("glow").getAsBoolean();
			if (o.has("bright")) { p.bright = o.get("bright").getAsBoolean(); p.brightSet = true; }
			if (o.has("interp")) p.interp = o.get("interp").getAsInt();
			if (o.has("delay")) p.delay = o.get("delay").getAsInt();
			if (o.has("scale")) p.scale = Plan.vec(o.get("scale"));
			if (o.has("rot")) p.rot = Plan.vec(o.get("rot"));
			if (o.has("offset")) p.offset = Plan.vec(o.get("offset"));
			if (o.has("keys")) for (var ke : o.getAsJsonArray("keys")) {
				JsonObject k = ke.getAsJsonObject();
				double[] prev = p.keys.isEmpty() ? null : p.keys.get(p.keys.size() - 1);
				double[] off = k.has("offset") ? Plan.vec(k.get("offset")) : prev != null ? new double[]{prev[1], prev[2], prev[3]} : p.offset;
				double[] sc = k.has("scale") ? Plan.vec(k.get("scale")) : prev != null ? new double[]{prev[4], prev[5], prev[6]} : p.scale;
				double[] ro = k.has("rot") ? Plan.vec(k.get("rot")) : prev != null ? new double[]{prev[7], prev[8], prev[9]} : p.rot;
				p.keys.add(new double[]{k.get("t").getAsInt(), off[0], off[1], off[2], sc[0], sc[1], sc[2], ro[0], ro[1], ro[2]});
			}
			JsonObject in = o.has("in") ? o.getAsJsonObject("in") : new JsonObject();
			p.in.read(in);
			if (in.has("anim")) p.inAnim = in.get("anim").getAsString();
			if (in.has("ticks")) p.inTicks = in.get("ticks").getAsInt();
			if (in.has("height")) p.height = in.get("height").getAsDouble();
			if (p.inTicks < 0) p.inTicks = switch (p.inAnim) { case "drop" -> 14; case "rise" -> 12; case "grow" -> 40; case "none" -> 1; default -> 8; };
			if (p.height < 0) p.height = p.inAnim.equals("rise") ? p.size + 0.2 : 6;
			if (o.has("out")) {
				JsonObject oo = o.getAsJsonObject("out");
				p.out = new Plan.When();
				p.out.read(oo);
				if (oo.has("anim")) p.outAnim = oo.get("anim").getAsString();
				if (oo.has("ticks")) p.outTicks = oo.get("ticks").getAsInt();
			}
			return p;
		}

		String tag() { return "se_prop_" + id.replaceAll("[^A-Za-z0-9_]", "_"); }
	}

	static final List<Prop> PROPS = new ArrayList<>();

	static void reset(Plan plan) {
		PROPS.clear();
		PROPS.addAll(plan.props);
		for (Prop p : PROPS) { p.inAt = -1; p.outAt = -1; p.spawned = false; p.gone = false; p.landed = false; p.settled = false; }
	}

	static double easeOutBack(double v) {
		v = clamp(v);
		double c = 1.70158, w = v - 1;
		return 1 + (c + 1) * w * w * w + c * w * w;
	}

	static double easeOutCubic(double v) { v = clamp(v); return 1 - Math.pow(1 - v, 3); }

	static double clamp(double v) { return Math.max(0, Math.min(1, v)); }

	/** The pose at tick t, or null once it's gone. */
	/**
	 * Base pose at u ticks after appearing: {ox, oy, oz, sx, sy, sz, pitch, yaw, roll}. Two keys ease in and out;
	 * three or more follow a smooth curve through every key at an even pace (no slow-down at each key).
	 */
	static double[] base(Prop p, int u) {
		if (p.keys.isEmpty()) return new double[]{p.offset[0], p.offset[1], p.offset[2], p.scale[0], p.scale[1], p.scale[2], p.rot[0], p.rot[1], p.rot[2]};
		List<double[]> k = p.keys;
		int n = k.size();
		if (u <= k.get(0)[0] || n == 1) return java.util.Arrays.copyOfRange(k.get(0), 1, 10);
		if (u >= k.get(n - 1)[0]) return java.util.Arrays.copyOfRange(k.get(n - 1), 1, 10);
		int i = 0;
		while (i < n - 2 && k.get(i + 1)[0] <= u) i++;
		double[] a = k.get(i), b = k.get(i + 1);
		double w = (u - a[0]) / (b[0] - a[0]);
		double[] r = new double[9];
		if (n == 2) {
			w = w * w * (3 - 2 * w);
			for (int c = 0; c < 9; c++) r[c] = a[c + 1] + (b[c + 1] - a[c + 1]) * w;
			return r;
		}
		double[] a0 = k.get(Math.max(0, i - 1)), b1 = k.get(Math.min(n - 1, i + 2));
		for (int c = 0; c < 9; c++) {   // Catmull-Rom through a0, a, b, b1
			double p0 = a0[c + 1], p1 = a[c + 1], p2 = b[c + 1], p3 = b1[c + 1];
			r[c] = 0.5 * (2 * p1 + (-p0 + p2) * w + (2 * p0 - 5 * p1 + 4 * p2 - p3) * w * w + (-p0 + 3 * p1 - 3 * p2 + p3) * w * w * w);
		}
		return r;
	}

	static double[] pose(Prop p, int t) {
		int u = t - p.inAt;
		double[] a = base(p, u);   // {ox, oy, oz, sx, sy, sz, pitch, yaw, roll}
		for (int i = 3; i < 6; i++) a[i] *= p.size * (p.text != null ? 4 : 1);   // text: size 1 = one block-tall line
		a[7] += p.yaw;
		if (p.text != null) a[6] = a[7] = 0;   // text already faces the camera: turning it too shows its back, mirrored and cut off (roll still tilts it)
		double h = a[4];
		double v = (u + 1) / (double) p.inTicks;
		switch (p.inAnim) {
			case "drop" -> {   // falls, accelerating, over 60% of the time; lands with a squash and a small stretch back
				int fall = Math.max(1, (int) Math.round(p.inTicks * 0.6));
				if (u < fall) { double f = (u + 1) / (double) fall; a[1] += p.height * (1 - f * f); }
				else {
					double w = (u - fall) / (double) Math.max(1, p.inTicks - fall);
					double k = w >= 1 ? 0 : Math.sin(Math.PI * w) * (1 - w);
					a[4] *= 1 - 0.22 * k; a[3] *= 1 + 0.12 * k; a[5] *= 1 + 0.12 * k;
				}
			}
			case "rise" -> a[1] -= p.height * (1 - easeOutBack(v));
			case "grow" -> a[4] *= easeOutCubic(v);   // grows up from its bottom (a mould filling, a pillar rising)
			case "none" -> { }
			default -> { double k = easeOutBack(v); a[3] *= k; a[4] *= k; a[5] *= k; }   // pop
		}
		int since = Math.max(0, u - p.inTicks);
		if (p.idle.contains("bob")) a[1] += 0.06 * Math.max(h, 0.5) * Math.sin(2 * Math.PI * since / 30.0) * Math.min(1, since / 10.0);
		if (p.idle.contains("spin")) a[7] += 3.0 * since;
		if (p.outAt >= 0 && t >= p.outAt) {
			double w = (t - p.outAt + 1) / (double) p.outTicks;
			if (w >= 1) return null;
			switch (p.outAnim) {
				case "drop" -> a[1] -= 8 * w * w;
				case "melt" -> { double k = 1 - w * w * (3 - 2 * w); a[4] *= Math.max(0.0001, k); }   // sinks into what replaced it
				case "none" -> { return null; }
				default -> {   // pop out: a small swell, then shrink to nothing
					double k = w < 0.25 ? 1 + 0.12 * (w / 0.25) : 1.12 * (1 - easeOutCubic((w - 0.25) / 0.75));
					a[3] *= k; a[4] *= k; a[5] *= k;
				}
			}
		}
		return a;
	}

	static final double[] HIDDEN_POSE = {0, 0, 0, 0.0001, 0.0001, 0.0001, 0, 0, 0};

	/**
	 * Transformation NBT. The display stands at the prop's bottom centre ("at"); the item model is centred on its
	 * origin, so it's lifted by half its height to stand on the ground. Rotation: yaw (around up), then pitch, then roll.
	 */
	static String transform(Prop p, double[] a) {
		double hp = Math.toRadians(a[6]) / 2, hy = Math.toRadians(a[7]) / 2, hr = Math.toRadians(a[8]) / 2;
		double cy = Math.cos(hy), sy = Math.sin(hy), cp = Math.cos(hp), sp = Math.sin(hp), cr = Math.cos(hr), sr = Math.sin(hr);
		// q = qYaw * qPitch * qRoll  (Y, then X, then Z)
		double qx = cy * sp * cr + sy * cp * sr, qy = sy * cp * cr - cy * sp * sr, qz = cy * cp * sr - sy * sp * cr, qw = cy * cp * cr + sy * sp * sr;
		// the model's reference point, relative to the bottom centre: an item model is centred, a block model starts at its corner
		// item models (blocks too) are centred on the display; text already draws upward from it (its bottom is "at")
		double lift = p.text != null ? 0 : a[4] / 2;
		double[] ref = {0, lift, 0};
		double[] piv = p.pivot != null ? p.pivot : new double[]{0, lift, 0};
		double[] v = rotate(qx, qy, qz, qw, ref[0] - piv[0], ref[1] - piv[1], ref[2] - piv[2]);
		return String.format(Locale.ROOT, "transformation:{left_rotation:[%.5ff,%.5ff,%.5ff,%.5ff],right_rotation:[0f,0f,0f,1f],"
				+ "translation:[%.4ff,%.4ff,%.4ff],scale:[%.4ff,%.4ff,%.4ff]}",
			qx, qy, qz, qw, a[0] + piv[0] + v[0], a[1] + piv[1] + v[1], a[2] + piv[2] + v[2], a[3], a[4], a[5]);
	}

	/** Rotate vector (x, y, z) by the unit quaternion (qx, qy, qz, qw). */
	static double[] rotate(double qx, double qy, double qz, double qw, double x, double y, double z) {
		double tx = 2 * (qy * z - qz * y), ty = 2 * (qz * x - qx * z), tz = 2 * (qx * y - qy * x);
		return new double[]{x + qw * tx + (qy * tz - qz * ty), y + qw * ty + (qz * tx - qx * tz), z + qw * tz + (qx * ty - qy * tx)};
	}

	private static com.google.gson.JsonObject MODELS;

	/** {model item id, x, y} for a block like "furnace[facing=east,lit=true]": the first variant matching every given property. */
	static Object[] blockModel(String b) {
		if (MODELS == null) try (var in = Props.class.getResourceAsStream("/sceneengine/block_models.json")) {
			MODELS = com.google.gson.JsonParser.parseString(new String(in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8)).getAsJsonObject();
		} catch (Exception e) { throw new IllegalStateException("block model index missing: " + e); }
		String name = (b.contains("[") ? b.substring(0, b.indexOf('[')) : b).replace("minecraft:", "");
		java.util.List<String> want = new java.util.ArrayList<>();
		if (b.contains("[")) for (String kv : b.substring(b.indexOf('[') + 1, b.lastIndexOf(']')).split(",")) want.add(kv.trim());
		if (!MODELS.has(name)) throw new IllegalArgumentException("unknown block for a prop: " + name);
		var rows = MODELS.getAsJsonArray(name);
		for (var r : rows) {
			var a = r.getAsJsonArray();
			java.util.List<String> have = java.util.Arrays.asList(a.get(0).getAsString().split(","));
			if (have.containsAll(want)) return new Object[]{a.get(1).getAsString(), a.get(2).getAsInt(), a.get(3).getAsInt()};
		}
		var a = rows.get(0).getAsJsonArray();
		return new Object[]{a.get(1).getAsString(), a.get(2).getAsInt(), a.get(3).getAsInt()};
	}

	/** Keeps the prop at its target (+ "at" as an offset) and fills {y} {x} {z} {hp} in a label from the target. */
	static void follow(MinecraftServer s, Prop p) {
		net.minecraft.world.entity.Entity e = p.follow.equals("player")
			? (s.getPlayerList().getPlayers().isEmpty() ? null : s.getPlayerList().getPlayers().get(0))
			: Specials.targets(Director.level(s), p.follow).stream().findFirst().orElse(null);
		if (e == null) return;
		Director.cmdAbs(s, String.format(Locale.ROOT, "tp @e[tag=%s,limit=1] %.3f %.3f %.3f", p.tag(), e.getX() + p.at[0], e.getY() + p.at[1], e.getZ() + p.at[2]));
		if (p.text != null && p.text.contains("{")) {
			String t = p.text.replace("{y}", String.valueOf(e.getBlockY())).replace("{x}", String.valueOf(e.getBlockX()))
				.replace("{z}", String.valueOf(e.getBlockZ()))
				.replace("{hp}", e instanceof net.minecraft.world.entity.LivingEntity le ? String.valueOf(Math.round(le.getHealth())) : "?");
			if (!t.equals(p.lastText)) {
				p.lastText = t;
				Director.cmdAbs(s, "data merge entity @e[tag=" + p.tag() + ",limit=1] {text:{text:\"" + t.replace("\"", "\\\"") + "\",color:\"" + p.color + "\",bold:" + (p.bold ? "1b" : "0b") + "}}");
			}
		}
	}

	/** Text and "bright" props always glow. A dropping prop is lit like open air (it dims at night): a display takes the
	 *  light of the block it stands in, so it used to fall almost black when a block already filled its landing spot. */
	static String light(Prop p) {
		if (p.bright || p.text != null) return ",brightness:{sky:15,block:15}";
		if (!p.brightSet && p.inAnim.equals("drop")) return ",brightness:{sky:15,block:0}";
		return "";
	}

	static String pos(double[] v) { return String.format(Locale.ROOT, "~%.3f ~%.3f ~%.3f", v[0], v[1], v[2]); }

	static void tick(MinecraftServer s, int t) {
		for (Prop p : PROPS) {
			if (p.gone) continue;
			if (p.inAt < 0) {
				int due = p.in.due();
				if (due < 0 || due > t) continue;
				p.inAt = Math.max(0, t);
			}
			if (p.out != null && p.outAt < 0) {
				int due = p.out.due();
				if (due >= 0 && due <= t) { p.outAt = t; Director.event(p.id + ".out", t, null); }
			}
			if (!p.spawned) {
				// blocks are drawn by an item_display too (block_display doesn't render in Flashback replays), through an
				// item definition that points at the block's own 3D model (resources: assets/sceneengine/items)
				String comps = p.block != null ? "\"minecraft:item_model\":\"sceneengine:" + p.blockModel + "\"" : "";
				if (p.glint) comps += (comps.isEmpty() ? "" : ",") + "\"minecraft:enchantment_glint_override\":true";
				if (p.components != null && !p.components.isEmpty()) comps += (comps.isEmpty() ? "" : ",") + p.components;
				String what = p.text != null
					? "text_display " + pos(p.at) + " {text:" + (p.rich != null ? p.rich : "{text:\"" + p.text.replace("\\", "\\\\").replace("\"", "\\\"") + "\",color:\"" + p.color
						+ "\",bold:" + (p.bold ? "1b" : "0b") + "}") + ",background:" + p.background + ",shadow:1b"
						+ ",billboard:\"center\",line_width:400"
					: "item_display " + pos(p.at) + " {item:{id:\"" + (p.block != null ? "minecraft:stone" : p.item) + "\",count:1"
					+ (comps.isEmpty() ? "" : ",components:{" + comps + "}") + "},item_display:\"none\"";
				// "in": none = there at once, at full size (a counter's next number); every other entrance starts from nothing
				double[] first = p.inAnim.equals("none") ? pose(p, t) : null;
				Director.cmd(s, "summon " + what + ",Tags:[\"se_prop\",\"" + p.tag() + "\"]"
					+ ",interpolation_duration:1" + (p.follow != null ? ",teleport_duration:1" : "") + (p.glow ? ",Glowing:1b" : "") + light(p)   /* text always glows: true colours at dusk and under shaders */ + "," + transform(p, first != null ? first : HIDDEN_POSE) + "}");
				p.spawned = true;
				Director.event(p.id + ".in", t, null);
			}
			int u = t - p.inAt;
			double[] a = pose(p, t);
			if (a == null) {
				Director.cmd(s, "kill @e[tag=" + p.tag() + "]");
				p.gone = true;
				Director.event(p.id + ".gone", t, null);
				continue;
			}
			// "landed" = the moment it is SEEN to arrive: for a drop that's when it hits (the squash plays after), else the end of its entrance
			int landAt = p.inAnim.equals("drop") ? Math.max(1, (int) Math.round(p.inTicks * 0.6)) - 1 : p.inTicks - 1;
			landAt += p.interp;   // the client glides p.interp ticks behind the server: sounds and particles wait for the picture
			if (!p.landed && u >= landAt) {
				p.landed = true;
				Director.event(p.id + ".landed", t, null);
				if (p.sound != null) Director.cmd(s, "playsound " + Plan.typeId(p.sound) + " block @a " + pos(p.at) + " 4 1");
			}
			if (!p.settled && u >= p.inTicks - 1) {
				p.settled = true;
				if (p.becomes != null) {   // the real block takes over from the display
					Director.cmd(s, "setblock " + pos(p.at) + " " + p.becomes);
					if (p.blend.equals("melt")) {   // the display stays and sinks into the new block (no hard swap)
						p.outAt = t + 1; p.outAnim = "melt"; p.outTicks = 16;
					} else {   // swap: the display stays 2 more ticks while the client builds the block's mesh (no empty frame)
						p.outAt = t + 2; p.outAnim = "none";
					}
				}
			}
			boolean moving = p.follow != null || u < p.inTicks + 1 || !p.idle.isEmpty() || p.outAt >= 0 || (!p.keys.isEmpty() && u <= p.keys.get(p.keys.size() - 1)[0] + 1);
			if (!moving && u % 5 != 0) continue;
			if (!moving && (u / 5) % 2 == 1) { a = a.clone(); a[3] *= 1.0001; a[4] *= 1.0001; a[5] *= 1.0001; }   // a real change, or nothing is sent
			if (p.follow != null) follow(s, p);
			Director.cmd(s, "data merge entity @e[tag=" + p.tag() + ",limit=1] {start_interpolation:" + p.delay + ",interpolation_duration:" + p.interp + ","
				+ transform(p, a) + "}");
		}
	}
}
