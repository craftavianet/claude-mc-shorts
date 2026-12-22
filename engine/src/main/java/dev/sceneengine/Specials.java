package dev.sceneengine;

import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.util.Mth;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Mob;
import net.minecraft.world.entity.Pose;
import net.minecraft.world.entity.ai.memory.MemoryModuleType;
import net.minecraft.world.entity.ai.memory.MemoryStatus;
import net.minecraft.world.entity.monster.hoglin.Hoglin;
import net.minecraft.world.entity.monster.piglin.AbstractPiglin;
import net.minecraft.world.entity.monster.warden.Warden;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Scene effects that plain commands can't do, written in a plan's events as commands starting with "!".
 * Positions are stage coordinates (like everything in a plan). A <target> is an entity type ("zombie": all of them),
 * a logged label ("creeper#1"), a cast member's id, or "tag:<name>" (entities given that tag in a summon).
 *
 *   !crack x y z stage            crack stage 0-9 on a block (-1 clears it)
 *   !walkmob <target> x z [speed] walk mobs to a point, turning first (speed in blocks per tick, default 0.12); logs <target>.arrived
 *   !face <target> x z            turn mobs to face a point
 *   !pose <target> POSE           STANDING, CROUCHING, SLEEPING, SWIMMING, SITTING, ROARING, SNIFFING, EMERGING, DIGGING ...
 *   !charge <target> [1|0]        a ghast opens its mouth to fire
 *   !aim <target> / !unaim <target>   draw a bow (or crossbow) and keep it trained on the player
 *   !path <target> ticks x y z x y z ...   move entities along a smooth curve through the points (!loop: closed loop)
 *   !fight <A> <B>                two sides fight until one is gone; logs fight.end. Works for mobs that never would by
 *                                 themselves (a warden digging away, piglins turning into zombies); wakes NoAI mobs
 *   !hp n                         set the player's health (hearts in the HUD)
 *   !warn n                       set the player's warden warning level (0-4)
 *   !shriek x y z                 make the sculk shrieker there shriek at the player
 *   !sleep x y z                  the player lies down in the bed there
 *   !timelapse from to ticks      ease the time of day from one value to another
 *   !ring x y z radius ticks [r g b]   a particle ring on the ground
 *   !ghost zombie|cow|bat x y z yaw ticks   a mob-shaped outline of particles that forms and falls apart
 *   !bump item x y z              a block jumps and settles (highlights it)
 *   !outline x1 y1 z1 x2 y2 z2 ticks [r g b]   a glowing box round those blocks (default yellow)
 */
final class Specials {
	record Walk(String target, double x, double z, double speed) {}
	record Curve(String target, int t0, int ticks, double[][] pts, boolean loop) {}
	record Ghost(int t0, String kind, double x, double y, double z, double yaw, int ticks) {}
	record Ring(int t0, double x, double y, double z, double r, int ticks, float[] rgb) {}
	record Bump(int t0, String tag) {}
	record Fight(String a, String b) {}
	record Box(int t0, double x1, double y1, double z1, double x2, double y2, double z2, int ticks, float[] rgb) {}
	static final List<Box> BOXES = new ArrayList<>();

	static final List<Walk> WALKS = new ArrayList<>();
	static final List<Curve> CURVES = new ArrayList<>();
	static final List<Ghost> GHOSTS = new ArrayList<>();
	static final List<Ring> RINGS = new ArrayList<>();
	static final List<Bump> BUMPS = new ArrayList<>();
	static final List<String> AIMERS = new ArrayList<>();
	static final List<Fight> FIGHTS = new ArrayList<>();
	static long[] lapse;   // {t0, from, to, ticks}
	static int bumps = 0;

	static void reset() {
		WALKS.clear(); BOXES.clear(); CURVES.clear(); GHOSTS.clear(); RINGS.clear(); BUMPS.clear(); AIMERS.clear(); FIGHTS.clear(); lapse = null; bumps = 0;
	}

	static double[] w(String x, String y, String z) {
		double[] o = Director.origin;
		return new double[]{o[0] + Double.parseDouble(x), o[1] + Double.parseDouble(y), o[2] + Double.parseDouble(z)};
	}

	static BlockPos block(String x, String y, String z) { double[] p = w(x, y, z); return BlockPos.containing(p[0], p[1], p[2]); }

	static List<Entity> targets(ServerLevel l, String sel) {
		List<Entity> out = new ArrayList<>();
		for (Entity e : l.getAllEntities()) {
			if (!e.isAlive() || e instanceof ServerPlayer && !(e instanceof Cast.Member)) continue;
			if (e instanceof Cast.Member m ? sel.equals(m.id) || sel.startsWith("tag:") && e.entityTags().contains(sel.substring(4))
				: sel.startsWith("tag:") ? e.entityTags().contains(sel.substring(4))
				: sel.contains("#") ? sel.equals(Director.labelOf(e))
				: BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString().equals(Plan.typeId(sel))) out.add(e);
		}
		return out;
	}

	static float yawTo(double fx, double fz, double tx, double tz) { return (float) Math.toDegrees(Math.atan2(-(tx - fx), tz - fz)); }

	static void turn(Entity e, float yaw) {
		if (e instanceof Cast.Member m) { m.face(yaw); return; }
		e.setYRot(yaw);
		if (e instanceof LivingEntity le) { le.setYHeadRot(yaw); le.setYBodyRot(yaw); }
	}

	/** Moves an entity by hand. A cast member's own physics would add a fall to it. */
	private static void place(Entity e, double x, double y, double z) {
		e.setPos(x, y, z);
		if (e instanceof Cast.Member m) { m.setDeltaMovement(0, 0, 0); m.resetFallDistance(); }
	}

	/** Runs one "!" command (the leading "!" removed). Returns false if it isn't one we know. */
	static boolean run(MinecraftServer s, int t, String c) {
		String[] a = c.trim().split("\\s+");
		ServerLevel l = Director.level(s);
		ServerPlayer sp = Director.mainPlayer(s);
		if (List.of("walkmob", "face", "pose", "charge", "aim", "path", "loop", "fight").contains(a[0]) && targets(l, a[1]).isEmpty())
			Director.problem("!" + a[0] + ": nothing here matches '" + a[1] + "'");
		switch (a[0]) {
			case "mark" -> { }   // does nothing: names a moment in the log (with an event "id")
			case "crack" -> l.destroyBlockProgress(7_700_000 + (a[1] + a[2] + a[3]).hashCode() % 100_000, block(a[1], a[2], a[3]), Integer.parseInt(a[4]));
			case "walkmob" -> { WALKS.removeIf(m -> m.target.equals(a[1])); double[] p = w(a[2], "0", a[3]);
				WALKS.add(new Walk(a[1], p[0], p[2], a.length > 4 ? Double.parseDouble(a[4]) : 0.12)); }
			case "face" -> { double[] p = w(a[2], "0", a[3]); for (Entity e : targets(l, a[1])) turn(e, yawTo(e.getX(), e.getZ(), p[0], p[2])); }
			case "pose" -> { Pose pose = Pose.valueOf(a[2].toUpperCase(Locale.ROOT)); for (Entity e : targets(l, a[1])) if (e instanceof Cast.Member m) m.hold(pose); else e.setPose(pose); }
			case "charge" -> { for (Entity e : targets(l, a[1])) if (e instanceof net.minecraft.world.entity.monster.Ghast g) g.setCharging(a.length < 3 || a[2].equals("1")); }
			case "aim" -> { for (Entity e : targets(l, a[1])) if (e instanceof Mob m) { m.setAggressive(true); m.startUsingItem(InteractionHand.MAIN_HAND); } AIMERS.add(a[1]); }
			case "unaim" -> { for (Entity e : targets(l, a[1])) if (e instanceof Mob m) { m.stopUsingItem(); m.setAggressive(false); } AIMERS.remove(a[1]); }
			case "path", "loop" -> {
				int n = (a.length - 3) / 3;
				double[][] pts = new double[n][];
				for (int k = 0; k < n; k++) pts[k] = w(a[3 + 3 * k], a[4 + 3 * k], a[5 + 3 * k]);
				CURVES.removeIf(q -> q.target.equals(a[1]));
				CURVES.add(new Curve(a[1], t, Integer.parseInt(a[2]), pts, a[0].equals("loop")));
			}
			case "fight" -> {
				if (targets(l, a[2]).isEmpty()) Director.problem("!fight: nothing here matches '" + a[2] + "'");
				FIGHTS.removeIf(f -> f.a.equals(a[1]) && f.b.equals(a[2]));
				FIGHTS.add(new Fight(a[1], a[2]));
			}
			case "hp" -> { if (sp != null) sp.setHealth(Float.parseFloat(a[1])); }
			case "warn" -> { if (sp != null) sp.getWardenSpawnTracker().setWarningLevel(Integer.parseInt(a[1])); }
			case "shriek" -> {
				BlockPos q = block(a[1], a[2], a[3]);
				if (l.getBlockEntity(q) instanceof net.minecraft.world.level.block.entity.SculkShriekerBlockEntity be && sp != null) be.tryShriek(l, sp);
				else Director.problem("!shriek: no sculk shrieker at " + a[1] + " " + a[2] + " " + a[3]);
			}
			case "sleep" -> {
				BlockPos q = block(a[1], a[2], a[3]);
				if (l.isBrightOutside()) Director.problem("!sleep in daytime: Minecraft wakes the player at once. Set the time to night first (time set 13000)");
				if (sp != null) { sp.startSleeping(q); Director.event("sleep", t, Map.of("bed", q.getX() + "," + q.getY() + "," + q.getZ())); }
			}
			case "timelapse" -> lapse = new long[]{t, Long.parseLong(a[1]), Long.parseLong(a[2]), Long.parseLong(a[3])};
			case "ring" -> { double[] p = w(a[1], a[2], a[3]);
				float[] rgb = a.length > 8 ? new float[]{Float.parseFloat(a[6]), Float.parseFloat(a[7]), Float.parseFloat(a[8])} : new float[]{1f, 0.1f, 0.06f};
				RINGS.add(new Ring(t, p[0], p[1] + 0.05, p[2], Double.parseDouble(a[4]), Integer.parseInt(a[5]), rgb)); }
			case "outline" -> {   // !outline x1 y1 z1 x2 y2 z2 ticks [r g b]: a glowing box drawn round blocks (corners inclusive)
				double[] p1 = w(a[1], a[2], a[3]), p2 = w(a[4], a[5], a[6]);
				float[] rgb = a.length > 10 ? new float[]{Float.parseFloat(a[8]), Float.parseFloat(a[9]), Float.parseFloat(a[10])} : new float[]{1f, 0.85f, 0.1f};
				BOXES.add(new Box(t, Math.floor(Math.min(p1[0], p2[0])), Math.floor(Math.min(p1[1], p2[1])), Math.floor(Math.min(p1[2], p2[2])),
					Math.floor(Math.max(p1[0], p2[0])) + 1, Math.floor(Math.max(p1[1], p2[1])) + 1, Math.floor(Math.max(p1[2], p2[2])) + 1, Integer.parseInt(a[7]), rgb));
			}
			case "ghost" -> { double[] p = w(a[2], a[3], a[4]); GHOSTS.add(new Ghost(t, a[1], p[0], p[1], p[2], Double.parseDouble(a[5]), Integer.parseInt(a[6]))); }
			case "bump" -> {
				BlockPos q = block(a[2], a[3], a[4]);
				String tag = "se_bump" + (bumps++);
				Director.cmdAbs(s, String.format(Locale.ROOT, "summon item_display %d.5 %d.5 %d.5 {Tags:[\"%s\"],item:{id:\"%s\",count:1},item_display:\"none\",brightness:{sky:15,block:15},"
					+ "transformation:{left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f],translation:[0f,0f,0f],scale:[1.02f,1.02f,1.02f]}}",
					q.getX(), q.getY(), q.getZ(), tag, Plan.typeId(a[1])));
				BUMPS.add(new Bump(t, tag));
			}
			default -> { return false; }
		}
		return true;
	}

	static void tick(MinecraftServer s, int t) {
		ServerLevel l = Director.level(s);
		ServerPlayer sp = Director.mainPlayer(s);
		for (Walk m : new ArrayList<>(WALKS)) {
			boolean all = true;
			for (Entity e : targets(l, m.target)) {
				double dx = m.x - e.getX(), dz = m.z - e.getZ(), d = Math.hypot(dx, dz);
				float want = yawTo(e.getX(), e.getZ(), m.x, m.z);
				float cur = e instanceof LivingEntity le ? le.getYHeadRot() : e.getYRot();
				float step = Math.max(-12f, Math.min(12f, Mth.wrapDegrees(want - cur)));
				turn(e, cur + step);
				if (d <= 0.25) continue;
				all = false;
				if (Math.abs(Mth.wrapDegrees(want - cur)) > 50) continue;   // turn first, then walk
				double k = Math.min(m.speed, d - 0.2) / d, nx = e.getX() + dx * k, nz = e.getZ() + dz * k;
				place(e, nx, ground(l, nx, e.getY(), nz), nz);   // works with NoAI mobs too; the legs animate from the movement
				if (e instanceof Mob mob) mob.getNavigation().stop();
			}
			if (all) { WALKS.remove(m); Director.event(m.target + ".arrived", t, null); }
		}
		for (Fight f : new ArrayList<>(FIGHTS)) fight(l, f, t);
		for (String tg : AIMERS) for (Entity e : targets(l, tg)) if (e instanceof Mob m && sp != null) {
			double dx = sp.getX() - m.getX(), dz = sp.getZ() - m.getZ(), dy = sp.getEyeY() - m.getEyeY();
			float yaw = (float) Math.toDegrees(Math.atan2(-dx, dz)), pit = (float) -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz)));
			turn(m, m.getYHeadRot() + Math.max(-15f, Math.min(15f, Mth.wrapDegrees(yaw - m.getYHeadRot()))));
			m.setXRot(pit);
		}
		for (Curve c : new ArrayList<>(CURVES)) {
			int u = t - c.t0;
			if (u > c.ticks && !c.loop) { CURVES.remove(c); Director.event(c.target + ".path_end", t, null); continue; }
			double uu = c.loop ? (u % c.ticks) / (double) c.ticks : u / (double) c.ticks;
			double[] q = spline(c.pts, uu, c.loop), q2 = spline(c.pts, Math.min(c.loop ? uu + 0.02 : 1.0, uu + 0.02), c.loop);
			double dx = q2[0] - q[0], dy = q2[1] - q[1], dz = q2[2] - q[2];
			float yaw = (float) Math.toDegrees(Math.atan2(-dx, dz)), pit = (float) -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz)));
			for (Entity e : targets(l, c.target)) { place(e, q[0], q[1], q[2]); turn(e, yaw); e.setXRot(pit); }
		}
		for (Ghost g : new ArrayList<>(GHOSTS)) ghost(s, g, t);
		for (Ring r : new ArrayList<>(RINGS)) {
			int u = t - r.t0;
			if (u > r.ticks) { RINGS.remove(r); continue; }
			if (u % 3 != 0) continue;
			int n = (int) Math.max(24, Math.min(160, r.r * 16));
			for (int k = 0; k < n; k++) {
				double ang = k * Math.PI * 2 / n;
				Director.cmdAbs(s, String.format(Locale.ROOT, "particle dust{color:[%.2f,%.2f,%.2f],scale:1.7} %.2f %.2f %.2f 0.04 0 0.04 0 2 force",
					r.rgb[0], r.rgb[1], r.rgb[2], r.x + r.r * Math.cos(ang), r.y, r.z + r.r * Math.sin(ang)));
			}
		}
		for (Box bx : new ArrayList<>(BOXES)) {
			int u = t - bx.t0;
			if (u > bx.ticks) { BOXES.remove(bx); continue; }
			if (u % 2 != 0) continue;
			double[][] c = {{bx.x1, bx.y1, bx.z1}, {bx.x2, bx.y2, bx.z2}};
			for (int ax = 0; ax < 3; ax++) for (int i = 0; i < 2; i++) for (int j = 0; j < 2; j++) {   // the 12 edges
				double[] from = new double[3];
				int o1 = (ax + 1) % 3, o2 = (ax + 2) % 3;
				from[o1] = c[i][o1]; from[o2] = c[j][o2];
				double len = c[1][ax] - c[0][ax];
				for (double d = 0; d <= len + 1e-6; d += 0.2) {
					from[ax] = c[0][ax] + d;
					Director.cmdAbs(s, String.format(Locale.ROOT, "particle dust{color:[%.2f,%.2f,%.2f],scale:0.6} %.2f %.2f %.2f 0 0 0 0 1 force",
						bx.rgb[0], bx.rgb[1], bx.rgb[2], from[0], from[1], from[2]));
				}
			}
		}
		for (Bump b : new ArrayList<>(BUMPS)) {
			int u = t - b.t0;
			String tf = "data merge entity @e[tag=" + b.tag + ",limit=1] {start_interpolation:0,interpolation_duration:%d,transformation:{left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f],translation:[0f,%.3ff,0f],scale:[%.3ff,%.3ff,%.3ff]}}";
			if (u == 1) Director.cmdAbs(s, String.format(Locale.ROOT, tf, 2, 0.42, 1.14, 1.14, 1.14));
			if (u == 3) Director.cmdAbs(s, String.format(Locale.ROOT, tf, 3, 0.0, 1.06, 0.94, 1.06));
			if (u == 6) Director.cmdAbs(s, String.format(Locale.ROOT, tf, 2, 0.0, 1.02, 1.02, 1.02));
			if (u == 9) { Director.cmdAbs(s, "kill @e[tag=" + b.tag + "]"); BUMPS.remove(b); }
		}
		if (lapse != null) {
			long u = t - lapse[0];
			if (u <= lapse[3]) { double e = u / (double) lapse[3]; e = e * e * (3 - 2 * e); Director.cmdAbs(s, "time set " + (lapse[1] + Math.round((lapse[2] - lapse[1]) * e))); }
			else lapse = null;
		}
	}

	/** In a plan with a !fight, a Warden must not start digging in the second before t = 0: once begun, it digs to the end. */
	static void keepWardensUp(MinecraftServer s) {
		if (Director.plan.events.stream().noneMatch(e -> e.cmds.stream().anyMatch(c -> c.startsWith("!fight")))) return;
		for (Entity e : Director.level(s).getAllEntities())
			if (e instanceof Warden w) w.getBrain().setMemoryWithExpiry(MemoryModuleType.DIG_COOLDOWN, net.minecraft.util.Unit.INSTANCE, 1200L);
	}

	/** Keeps both sides of a fight on each other: whoever has no living enemy in sight gets the nearest one. Checked every
	 *  other tick, because mobs drop a target, or pick the player, by their own rules. */
	private static void fight(ServerLevel l, Fight f, int t) {
		List<Entity> a = targets(l, f.a), b = targets(l, f.b);
		if (a.isEmpty() || b.isEmpty()) {
			FIGHTS.remove(f);
			Director.event("fight.end", t, Map.of("winner", !a.isEmpty() ? f.a : !b.isEmpty() ? f.b : "nobody"));
			return;
		}
		if (t % 2 != 0) return;
		for (Entity e : a) if (e instanceof Mob m) engage(m, b, a);
		for (Entity e : b) if (e instanceof Mob m) engage(m, a, b);
	}

	private static void engage(Mob m, List<Entity> enemies, List<Entity> own) {
		if (m.isNoAi()) m.setNoAi(false);
		// outside the Nether these turn into zombies after 15 seconds
		if (m instanceof AbstractPiglin p) p.setImmuneToZombification(true);
		if (m instanceof Hoglin h) h.setImmuneToZombification(true);
		LivingEntity target = m.getTarget();
		if (target == null || !target.isAlive() || own.contains(target) || !enemies.contains(target)) {
			target = null;
			double best = Double.MAX_VALUE;
			for (Entity e : enemies) if (e != m && !own.contains(e) && e instanceof LivingEntity le && m.distanceToSqr(e) < best) { best = m.distanceToSqr(e); target = le; }
			if (target == null) return;
		}
		var brain = m.getBrain();
		if (m instanceof Warden w) {
			// a summoned warden has no dig cooldown, and digging away outranks fighting; and it drops a target it isn't angry at
			brain.setMemoryWithExpiry(MemoryModuleType.DIG_COOLDOWN, net.minecraft.util.Unit.INSTANCE, 1200L);
			w.increaseAngerAt(target, 150, false);
			if (w.getTarget() != target) w.setAttackTarget(target);
		} else if (brain.checkMemory(MemoryModuleType.ATTACK_TARGET, MemoryStatus.REGISTERED)) {   // mobs that think with a "brain"
			if (brain.checkMemory(MemoryModuleType.ANGRY_AT, MemoryStatus.REGISTERED))   // a piglin only keeps a target it's angry at
				brain.setMemoryWithExpiry(MemoryModuleType.ANGRY_AT, target.getUUID(), 600L);
			brain.eraseMemory(MemoryModuleType.AVOID_TARGET);   // piglins and hoglins run from a larger group
			if (m.getTarget() != target) {
				brain.eraseMemory(MemoryModuleType.CANT_REACH_WALK_TARGET_SINCE);
				brain.setMemory(MemoryModuleType.ATTACK_TARGET, target);
			}
		} else if (m.getTarget() != target) m.setTarget(target);
	}

	/** The scene is over: name every mob walk that never got there. */
	static void finish() {
		for (Walk m : WALKS) Director.problem("!walkmob " + m.target + " never arrived");
	}

	/** The floor under (x, z) near height y: the top of the first solid block from y + 1.5 down to y - 3. */
	static double ground(ServerLevel l, double x, double y, double z) {
		BlockPos.MutableBlockPos m = new BlockPos.MutableBlockPos();
		for (int k = (int) Math.floor(y + 1.5); k >= (int) Math.floor(y) - 3; k--) {
			m.set(Mth.floor(x), k, Mth.floor(z));
			var shape = l.getBlockState(m).getCollisionShape(l, m);
			if (!shape.isEmpty()) return k + shape.max(net.minecraft.core.Direction.Axis.Y);
		}
		return y;
	}

	/** Catmull-Rom point at u in 0..1 through the points (closed if loop). */
	static double[] spline(double[][] p, double u, boolean loop) {
		int n = p.length;
		if (n == 1) return p[0];
		int segs = loop ? n : n - 1;
		double f = Math.max(0, Math.min(0.999999, u)) * segs;
		int i = (int) f;
		double s = f - i;
		double[] p0 = p[loop ? Math.floorMod(i - 1, n) : Math.max(0, i - 1)], p1 = p[i % n], p2 = p[loop ? (i + 1) % n : Math.min(n - 1, i + 1)],
			p3 = p[loop ? (i + 2) % n : Math.min(n - 1, i + 2)];
		double[] r = new double[3];
		for (int k = 0; k < 3; k++)
			r[k] = 0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * s + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * s * s + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * s * s * s);
		return r;
	}

	// mob-shaped boxes {x1, y1, z1, x2, y2, z2}, feet at y = 0, facing +z
	static final double[][] ZOMBIE = {{-0.25, 1.5, -0.25, 0.25, 2.0, 0.25}, {-0.25, 0.75, -0.125, 0.25, 1.5, 0.125},
		{-0.5, 0.75, -0.125, -0.25, 1.5, 0.125}, {0.25, 0.75, -0.125, 0.5, 1.5, 0.125}, {-0.25, 0, -0.125, 0, 0.75, 0.125}, {0, 0, -0.125, 0.25, 0.75, 0.125}};
	static final double[][] COW = {{-0.375, 0.75, -0.5, 0.375, 1.375, 0.625}, {-0.25, 0.875, 0.625, 0.25, 1.375, 0.875},
		{-0.375, 0, -0.5, -0.125, 0.75, -0.25}, {0.125, 0, -0.5, 0.375, 0.75, -0.25}, {-0.375, 0, 0.375, -0.125, 0.75, 0.625}, {0.125, 0, 0.375, 0.375, 0.75, 0.625}};
	static final double[][] BAT = {{-0.19, 1.1, -0.19, 0.19, 1.45, 0.19}, {-0.75, 1.2, -0.06, -0.19, 1.4, 0.06}, {0.19, 1.2, -0.06, 0.75, 1.4, 0.06}};
	static final Map<String, List<double[]>> SHAPES = new java.util.HashMap<>();

	static List<double[]> shape(String kind) {
		return SHAPES.computeIfAbsent(kind, k -> {
			double[][] boxes = k.equals("cow") ? COW : k.equals("bat") ? BAT : ZOMBIE;
			List<double[]> pts = new ArrayList<>();
			double st = 0.125;
			for (double[] b : boxes)
				for (double x = b[0]; x <= b[3] + 1e-6; x += st) for (double y = b[1]; y <= b[4] + 1e-6; y += st) for (double z = b[2]; z <= b[5] + 1e-6; z += st)
					if (Math.abs(x - b[0]) < 1e-6 || Math.abs(x - b[3]) < 1e-6 || Math.abs(y - b[1]) < 1e-6 || Math.abs(y - b[4]) < 1e-6
						|| Math.abs(z - b[2]) < 1e-6 || Math.abs(z - b[5]) < 1e-6) pts.add(new double[]{x, y, z});
			return pts;
		});
	}

	/** Forms from the feet up over 55% of its time, shimmers, then falls apart into soul smoke. */
	static void ghost(MinecraftServer s, Ghost g, int t) {
		int u = t - g.t0;
		if (u > g.ticks + 14) { GHOSTS.remove(g); return; }
		double cy = Math.cos(Math.toRadians(g.yaw)), sy = Math.sin(Math.toRadians(g.yaw));
		double form = Math.min(1.0, u / (g.ticks * 0.55));
		double top = (g.kind.equals("bat") ? 1.6 : g.kind.equals("cow") ? 1.45 : 2.0) * form;
		if (u <= g.ticks) {
			if (u % 2 == 0) for (double[] q : shape(g.kind)) if (q[1] <= top + 0.01 && (g.kind.equals("bat") || Math.floorMod((int) (q[0] * 8 + q[1] * 8 + q[2] * 8) + u / 2, 2) == 0)) {
				double bob = g.kind.equals("bat") ? 0.25 * Math.sin(u * 0.6) : 0;
				Director.cmdAbs(s, String.format(Locale.ROOT, "particle dust{color:[0.55,0.95,1.0],scale:0.75} %.3f %.3f %.3f 0 0 0 0 1 force",
					g.x + q[0] * cy - q[2] * sy, g.y + q[1] + bob, g.z + q[0] * sy + q[2] * cy));
			}
			if (u % 3 == 0) Director.cmdAbs(s, String.format(Locale.ROOT, "particle sculk_soul %.2f %.2f %.2f 0.25 0.4 0.25 0.01 2 force", g.x, g.y + top * 0.6, g.z));
		} else if (u == g.ticks + 1) {
			Director.cmdAbs(s, String.format(Locale.ROOT, "particle sculk_soul %.2f %.2f %.2f 0.35 0.6 0.35 0.05 40 force", g.x, g.y + 0.9, g.z));
			Director.cmdAbs(s, String.format(Locale.ROOT, "particle soul %.2f %.2f %.2f 0.4 0.3 0.4 0.02 16 force", g.x, g.y + 0.4, g.z));
			Director.cmdAbs(s, String.format(Locale.ROOT, "playsound minecraft:block.sculk.spread block @a %.2f %.2f %.2f 1.6 0.7", g.x, g.y, g.z));
		}
	}
}
