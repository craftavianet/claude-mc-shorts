package dev.sceneengine;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/**
 * A scene plan, read from JSON. Every position is relative to the stage origin: x and z are world x and z, y = 0 is
 * standing on the grass of the flat world. Times are scene ticks (20 per second), counted on the server from t = 0.
 * See README.md for the full schema.
 */
final class Plan {
	String name;
	String world;
	int warmup = 60;   // client ticks in the world before recording starts (chunks render, mobs settle)
	int lead = 20;     // recorded ticks before t = 0
	int length = 200;  // scene length: t runs 0..length
	int tail = 20;     // recorded ticks after the scene ends
	boolean freeze = true;
	String stageType = "flat";   // "flat" (superflat), "natural" (normal terrain, fixed seed) or "world" (a copy of a real map)
	boolean keepEntities = false; // the map's own mobs, paintings and item frames stay (default for "world"), instead of a cleared stage
	String seed = "scene";
	Integer atY = null;           // stage "at" with three numbers: search down from this y for the floor
	boolean structures = false;   // natural: generate villages, shipwrecks etc. (off by default: they get in the way of a set)
	String dimension = "overworld";   // "overworld", "nether" or "end": where the scene is staged and filmed
	int[] at = null;              // natural: stage origin x, z (else: the engine finds a flat, dry plains spot)
	int[] level = {-14, -24, 14, 14};   // natural: x1, z1, x2, z2 box (relative) raised to one flat grass level, cleared of trees   // mobs stand still (/tick freeze) from staging until t = 0

	double[] playerPos = {0, 0, 0};
	Float playerYaw = null, playerPitch = 0f;
	double[] playerFace = null;
	String gamemode = "survival";
	boolean protect = true;   // Resistance V + Saturation, so the player can't die but mobs still treat them as a target

	final List<String> setup = new ArrayList<>();
	final List<Event> events = new ArrayList<>();
	final List<Action> actions = new ArrayList<>();
	final List<String> watch = new ArrayList<>();
	final List<Camera> cameras = new ArrayList<>();
	final List<CastMember> cast = new ArrayList<>();   // more players who act (Cast)
	final List<Props.Prop> props = new ArrayList<>();
	com.google.gson.JsonObject worldRules;   // the plan's "rules" block (WorldRules)
	// "slow" windows: {from, to, rate}. Scene ticks from..to-1 run at `rate` game ticks per real second while recording
	// (default 4), so a heavy burst (hundreds of blocks or mobs in one tick) reaches the recording on its own tick
	// instead of clumping. The replay plays one tick per 1/20 s whatever the speed was, so the video is normal speed.
	final List<float[]> slow = new ArrayList<>();

	/** Game ticks per real second at scene tick t: 20, or the rate of the "slow" window t falls in. */
	float rateAt(int t) {
		for (float[] w : slow) if (t >= w[0] && t < w[1]) return w[2];
		return 20f;
	}
	int exportWidth = 1080, exportHeight = 1920, exportFps = 60;
	long exportTimeOfDay = -1;   // draw the export at this time of day (e.g. record at night so zombies don't burn, show it at 1000)

	/** Something that happens at a tick: a fixed t, or `delay` ticks after a named event fires. */
	static class When {
		Integer t;            // absolute scene tick
		String after;         // or: an event name ("start", "creeper.swell_start", "<id>.arrived", ...)
		int delay = 0;
		String id;            // optional: this item's own event name in the log

		/** Tick this is due at, or -1 if its trigger hasn't fired yet. */
		int due() {
			if (t != null) return t;
			Integer at = Director.firstTick(after);
			return at == null ? -1 : at + delay;
		}

		void read(JsonObject o) {
			if (o.has("t")) t = o.get("t").getAsInt();
			if (o.has("after")) after = o.get("after").getAsString();
			if (o.has("delay")) delay = o.get("delay").getAsInt();
			if (o.has("id")) id = o.get("id").getAsString();
			if (t == null && after == null) t = 0;
		}
	}

	static final class Event extends When {
		final List<String> cmds = new ArrayList<>();
		int every = 0;    // repeat every N ticks...
		int until = -1;   // ...up to and including this tick (default: scene end)
		int nextRun = -1;
		boolean finished = false;
	}

	static final class Action extends When {
		String kind;
		String who;       // a cast member's id; null = the main player
		JsonObject args;
		boolean started = false;
	}

	/** One of the "cast": a player of its own, with a skin, gear and orders ("who" in the actions). */
	static final class CastMember {
		String id, name, team;
		boolean slim, nametag;
		double[] pos, face;
		Float yaw;
		float health = 20;
		JsonObject gear;
		java.util.UUID uuid;
	}

	static final class Camera {
		String name;
		double[] pos, look;
		Integer fov;   // vertical field of view in degrees (game default 70)
		/** A moving camera: keys at scene ticks, eased between (Flashback's smooth interpolation). */
		final List<Key> keys = new ArrayList<>();
		boolean pov = false;          // first person through the player's eyes, with the real HUD (hotbar, XP bar)
		boolean framed = false;       // a "frame" camera: tools/frame_cameras.py turns it into keys from the log before export
		Integer from, to;             // scene ticks to export (default: the whole scene)
		Integer guiScale;             // HUD size for a pov export (default 5; Minecraft caps it at width / 320)
		Integer width, height;        // this camera's export size (default: the plan's)
		Integer fps;                  // this camera's frame rate (e.g. 60 for half-speed slow motion in the edit)
	}

	static final class Key {
		int t;
		double[] pos, look;
		Float fov;
		float roll;   // degrees the picture tilts (a drone banking, a barrel roll)
	}

	static double[] vec(JsonElement e) {
		JsonArray a = e.getAsJsonArray();
		return new double[]{a.get(0).getAsDouble(), a.get(1).getAsDouble(), a.get(2).getAsDouble()};
	}

	/** The block a coordinate is in (-10.5 is in block -11). */
	private static int block(JsonElement e) { return (int) Math.floor(e.getAsDouble()); }

	static Plan load(Path file) throws Exception {
		JsonObject o = JsonParser.parseString(Files.readString(file)).getAsJsonObject();
		Plan p = new Plan();
		p.name = o.has("name") ? o.get("name").getAsString() : file.getFileName().toString().replaceFirst("\\.json$", "");
		p.world = o.has("world") ? o.get("world").getAsString() : "scene-" + p.name.replaceAll("[^A-Za-z0-9_-]", "_");
		if (o.has("warmup")) p.warmup = o.get("warmup").getAsInt();
		if (o.has("lead")) p.lead = o.get("lead").getAsInt();
		if (o.has("length")) p.length = o.get("length").getAsInt();
		if (o.has("tail")) p.tail = o.get("tail").getAsInt();
		if (o.has("freeze")) p.freeze = o.get("freeze").getAsBoolean();
		if (o.has("stage")) {
			JsonObject st = o.getAsJsonObject("stage");
			if (st.has("type")) p.stageType = st.get("type").getAsString();
			if (!List.of("flat", "natural", "world").contains(p.stageType))
				throw new IllegalArgumentException("stage.type must be flat, natural or world, not " + p.stageType);
			p.keepEntities = st.has("keepEntities") ? st.get("keepEntities").getAsBoolean() : p.stageType.equals("world");
			if (st.has("seed")) p.seed = st.get("seed").getAsString();
			if (st.has("structures")) p.structures = st.get("structures").getAsBoolean();
			if (st.has("dimension")) {
				p.dimension = st.get("dimension").getAsString().toLowerCase(java.util.Locale.ROOT).replace("minecraft:", "").replace("the_", "");
				if (!List.of("overworld", "nether", "end").contains(p.dimension))
					throw new IllegalArgumentException("stage.dimension must be overworld, nether or end, not " + st.get("dimension").getAsString());
			}
			if (st.has("level") && st.get("level").isJsonPrimitive() && !st.get("level").getAsBoolean()) p.level = null;   // "level": false = real terrain untouched
			else if (st.has("level")) { var lv = st.getAsJsonArray("level"); p.level = new int[]{lv.get(0).getAsInt(), lv.get(1).getAsInt(), lv.get(2).getAsInt(), lv.get(3).getAsInt()}; }
			if (st.has("at")) {   // [x, z], or [x, y, z]: stand on the first floor found going down from y (layered places: the Nether, caves)
				var a = st.getAsJsonArray("at");
				if (a.size() >= 3) { p.at = new int[]{block(a.get(0)), block(a.get(2))}; p.atY = block(a.get(1)); }
				else p.at = new int[]{block(a.get(0)), block(a.get(1))};
			}
		}
		// the engine deletes and rebuilds the "flat" and "natural" saves, and films in (and changes) the "world" one: it may
		// only ever touch its own, never a save the player keeps
		if (!p.world.matches("scene-[A-Za-z0-9_-]+"))
			throw new IllegalArgumentException("\"world\" must start with \"scene-\" and hold only letters, digits, _ and -, not \"" + p.world
				+ "\" (the engine changes that save)" + (p.stageType.equals("world") ? "; tools/scene.py makes the copy of the map and fills this in" : ""));
		if (o.has("player")) {
			JsonObject pl = o.getAsJsonObject("player");
			if (pl.has("pos")) p.playerPos = vec(pl.get("pos"));
			if (pl.has("yaw")) p.playerYaw = pl.get("yaw").getAsFloat();
			if (pl.has("pitch")) p.playerPitch = pl.get("pitch").getAsFloat();
			if (pl.has("face")) p.playerFace = vec(pl.get("face"));
			if (pl.has("gamemode")) p.gamemode = pl.get("gamemode").getAsString();
			if (pl.has("protect")) p.protect = pl.get("protect").getAsBoolean();
		}
		if (o.has("setup")) for (JsonElement e : o.getAsJsonArray("setup")) p.setup.add(e.getAsString());
		// extra people: mannequins with their own skins (the skin files come from "looks" -> people; scene.py packs them)
		if (o.has("people")) for (JsonElement e : o.getAsJsonArray("people")) {
			JsonObject pe = e.getAsJsonObject();
			String id = pe.get("id").getAsString();
			double[] at = pe.has("at") ? vec(pe.get("at")) : new double[]{0, 0, 0};
			float yaw = pe.has("yaw") ? pe.get("yaw").getAsFloat() : 0;
			String model = pe.has("model") ? pe.get("model").getAsString() : "wide";
			boolean skin = !pe.has("skin") || pe.get("skin").getAsBoolean();
			String profile = skin ? "{texture:\"sceneengine:entity/people/" + id + "\",model:\"" + model + "\"}" : "{name:\"" + id + "\"}";
			p.setup.add(String.format(java.util.Locale.ROOT, "summon mannequin ~%.3f ~%.3f ~%.3f {profile:%s,Tags:[\"%s\"],Rotation:[%.1ff,0f],hide_description:1b%s}",
				at[0], at[1], at[2], profile, id, yaw, pe.has("pose") ? ",pose:\"" + pe.get("pose").getAsString() + "\"" : ""));
		}
		if (o.has("cast")) for (JsonElement e : o.getAsJsonArray("cast")) p.cast.add(castMember(e.getAsJsonObject(), p.cast));
		if (o.has("events")) for (JsonElement e : o.getAsJsonArray("events")) {
			JsonObject eo = e.getAsJsonObject();
			Event ev = new Event();
			ev.read(eo);
			JsonElement c = eo.get("cmd");
			if (c == null) throw new IllegalArgumentException("event without \"cmd\": " + eo);
			if (c.isJsonArray()) for (JsonElement ce : c.getAsJsonArray()) ev.cmds.add(ce.getAsString());
			else ev.cmds.add(c.getAsString());
			if (eo.has("every")) ev.every = eo.get("every").getAsInt();
			if (eo.has("until")) ev.until = eo.get("until").getAsInt();
			p.events.add(ev);
		}
		if (o.has("actions")) for (JsonElement e : o.getAsJsonArray("actions")) {
			JsonObject ao = e.getAsJsonObject();
			Action a = new Action();
			a.read(ao);
			if (!ao.has("do")) throw new IllegalArgumentException("action without \"do\": " + ao);
			a.kind = ao.get("do").getAsString();
			if (ao.has("who") && !ao.get("who").getAsString().equals("player")) a.who = ao.get("who").getAsString();
			a.args = ao;
			p.actions.add(a);
		}
		if (o.has("watch")) for (JsonElement e : o.getAsJsonArray("watch")) p.watch.add(typeId(e.getAsString()));
		if (o.has("cameras")) for (JsonElement e : o.getAsJsonArray("cameras")) p.cameras.add(camera(e.getAsJsonObject(), p.cameras.size()));
		if (o.has("rules")) p.worldRules = o.getAsJsonObject("rules");
		if (o.has("slow")) {
			JsonElement se = o.get("slow");
			var list = se.isJsonArray() ? se.getAsJsonArray() : new com.google.gson.JsonArray();
			if (!se.isJsonArray()) list.add(se);
			for (JsonElement e : list) {
				JsonObject so = e.getAsJsonObject();
				if (!so.has("from") || !so.has("to")) throw new IllegalArgumentException("\"slow\" needs \"from\" and \"to\" (scene ticks): " + so);
				int from = so.get("from").getAsInt(), to = so.get("to").getAsInt();
				float rate = so.has("rate") ? so.get("rate").getAsFloat() : 4f;
				if (to <= from) throw new IllegalArgumentException("\"slow\": \"to\" must be after \"from\": " + so);
				if (rate < 1f || rate > 20f) throw new IllegalArgumentException("\"slow\": \"rate\" is game ticks per second, 1 to 20: " + so);
				p.slow.add(new float[]{from, to, rate});
			}
		}
		if (o.has("props")) for (JsonElement e : o.getAsJsonArray("props")) p.props.add(Props.Prop.read(e.getAsJsonObject(), p.props.size()));
		if (o.has("export")) {
			JsonObject x = o.getAsJsonObject("export");
			if (x.has("width")) p.exportWidth = x.get("width").getAsInt();
			if (x.has("height")) p.exportHeight = x.get("height").getAsInt();
			if (x.has("fps")) p.exportFps = x.get("fps").getAsInt();
			if (x.has("timeOfDay")) p.exportTimeOfDay = x.get("timeOfDay").getAsLong();
		}
		return p;
	}

	private static CastMember castMember(JsonObject o, List<CastMember> before) {
		CastMember c = new CastMember();
		c.id = o.has("id") ? o.get("id").getAsString() : "";
		if (!c.id.matches("[\\p{L}\\p{N}_.-]+") || c.id.equals("player"))
			throw new IllegalArgumentException("every cast member needs an \"id\" of letters, digits, _ . or - (and not \"player\"): " + o);
		c.name = o.has("name") ? o.get("name").getAsString() : c.id;
		if (c.name.isEmpty() || c.name.length() > 16) throw new IllegalArgumentException("cast '" + c.id + "': a player's name is 1 to 16 characters long: \"" + c.name + "\"");
		if (c.name.matches("Actor\\d*")) throw new IllegalArgumentException("cast '" + c.id + "': the main player is called " + c.name + ", pick another \"name\"");
		for (CastMember b : before) {
			if (b.id.equals(c.id)) throw new IllegalArgumentException("two cast members with the id '" + c.id + "'");
			if (b.name.equals(c.name)) throw new IllegalArgumentException("two cast members with the name '" + c.name + "': skins and teams go by name");
		}
		c.slim = o.has("slim") && o.get("slim").getAsBoolean();
		c.nametag = o.has("nametag") && o.get("nametag").getAsBoolean();
		if (o.has("team")) c.team = o.get("team").getAsString();
		c.pos = o.has("pos") ? vec(o.get("pos")) : new double[]{0, 0, 0};
		if (o.has("yaw")) c.yaw = o.get("yaw").getAsFloat();
		if (o.has("face")) c.face = vec(o.get("face"));
		if (o.has("health")) c.health = o.get("health").getAsFloat();
		if (c.health < 1 || c.health > 1024) throw new IllegalArgumentException("cast '" + c.id + "': \"health\" is 1 to 1024");
		if (o.has("gear")) c.gear = o.getAsJsonObject("gear");
		int same = 0;
		for (CastMember b : before) if (b.slim == c.slim) same++;
		c.uuid = uuid(c.id, c.slim, same);
		return c;
	}

	// the game's 18 default skins, slim arms first, in the order it picks them by UUID. Left out: the two that the main
	// player wears and a "looks" skin is painted over (slim/efe = 2, wide/noor = 14)
	private static final int[] SLIM = {0, 3, 7, 5, 1, 8, 6, 4}, WIDE = {15, 12, 9, 17, 11, 16, 10, 13};

	/** A player's default skin comes from their UUID: one that gives the n-th member of a kind a face nobody else has. */
	static java.util.UUID uuid(String id, boolean slim, int n) {
		int want = (slim ? SLIM : WIDE)[n % 8];
		for (int k = 0; ; k++) {
			var u = java.util.UUID.nameUUIDFromBytes(("cast:" + id + ":" + k).getBytes(java.nio.charset.StandardCharsets.UTF_8));
			if (Math.floorMod(u.hashCode(), 18) == want) return u;
		}
	}

	static Camera camera(JsonObject co, int n) {

			Camera c = new Camera();
			c.name = co.has("name") ? co.get("name").getAsString() : "cam" + (n + 1);
			if (co.has("pos")) c.pos = vec(co.get("pos"));
			if (co.has("look")) c.look = vec(co.get("look"));
			if (co.has("fov")) c.fov = co.get("fov").getAsInt();
			if (co.has("pov")) c.pov = co.get("pov").getAsBoolean();
			if (co.has("from")) c.from = co.get("from").getAsInt();
			if (co.has("to")) c.to = co.get("to").getAsInt();
			if (co.has("guiScale")) c.guiScale = co.get("guiScale").getAsInt();
			if (co.has("width")) c.width = co.get("width").getAsInt();
			if (co.has("fps")) c.fps = co.get("fps").getAsInt();
			if (co.has("height")) c.height = co.get("height").getAsInt();
			if (co.has("keys")) for (JsonElement ke : co.getAsJsonArray("keys")) {
				JsonObject ko = ke.getAsJsonObject();
				Key k = new Key();
				k.t = ko.get("t").getAsInt();
				k.pos = vec(ko.get("pos"));
				k.look = vec(ko.get("look"));
				if (ko.has("fov")) k.fov = ko.get("fov").getAsFloat();
				if (ko.has("roll")) k.roll = ko.get("roll").getAsFloat();
				c.keys.add(k);
			}
			if (c.pos == null && !c.keys.isEmpty()) { c.pos = c.keys.get(0).pos; c.look = c.keys.get(0).look; }
			if (c.pos == null && co.has("frame")) { c.framed = true; c.pos = new double[]{0, 0, 0}; c.look = new double[]{0, 0, 1}; }
			if (c.pos == null && !c.pov) throw new IllegalArgumentException("camera " + c.name + " needs pos+look, keys, or pov");
				return c;
	}

	static String typeId(String s) { return s.contains(":") ? s : "minecraft:" + s; }
}
