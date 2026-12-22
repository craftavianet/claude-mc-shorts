package dev.sceneengine;

import com.google.gson.JsonObject;
import net.minecraft.client.Minecraft;
import net.minecraft.client.player.ClientInput;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.player.Input;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.Vec2;
import net.minecraft.world.phys.Vec3;

import java.util.Map;

/**
 * The scripted main player. Their keyboard is swapped for an analog input (walk in any direction while looking anywhere;
 * the game itself turns the body after the legs, like a real player), and their head follows a damped spring, so turns
 * ease in and out instead of snapping. The player is a normal survival player, so mobs see, chase and react to them.
 *
 * Actions start when the server's scene clock reaches their tick (or their trigger event has fired). Menu actions
 * (open, inventory, hover, click, close, command) are in Menus. An action with a "who" belongs to a cast member, not to
 * this player: tick() skips it.
 */
final class Actor {
	static final class ScriptedInput extends ClientInput {
		float fwd, left;
		boolean jump, sprint, sneak;

		@Override
		public void tick() {
			keyPresses = new Input(fwd > 0.2f, fwd < -0.2f, left > 0.2f, left < -0.2f, jump, sneak, sprint);
			float m = (float) Math.hypot(fwd, left);
			moveVector = m > 1 ? new Vec2(left / m, fwd / m) : new Vec2(left, fwd);
		}
	}

	private static final ScriptedInput IN = new ScriptedInput();
	private static ClientInput original;

	// head spring
	private static double yaw, pitch, yawV, pitchV, tYaw, tPitch, omega = 8;
	private static boolean headInit = false;
	private static double sway = 1;          // 0 = the head holds still (a menu is open)

	// current orders
	private static double[] walkTo;          // world coordinates
	private static double walkSpeed = 1, walkWithin = 0.25;
	private static boolean walkSprint = false, lookPath = true;
	private static String walkId;
	private static double walkBest; private static int walkStuck = 0;   // how close it got, and ticks since it last got closer
	private static double[] lookPoint;        // world coordinates
	private static String lookEntityType;     // a type, a cast member's id or a label
	private static Float lookYaw, lookPitch;
	private static String attackType; private static double attackRange = 4.5; private static int attackWait = -1; private static String attackId;
	private static boolean jumpNow = false;
	private static net.minecraft.core.BlockPos mineAt; private static String mineId; private static int digLeft = 0; private static boolean mining = false;

	static void reset() {
		IN.fwd = IN.left = 0; IN.jump = IN.sprint = IN.sneak = false;
		yaw = pitch = yawV = pitchV = tYaw = tPitch = 0; omega = 8; headInit = false; sway = 1;
		walkTo = null; walkStuck = 0; walkSpeed = 1; walkWithin = 0.25; walkSprint = false; lookPath = true; walkId = null;
		lookPoint = null; lookEntityType = null; lookYaw = null; lookPitch = null;
		attackType = null; attackWait = -1; attackId = null; jumpNow = false;
		mineAt = null; mineId = null; digLeft = 0; mining = false;
		Menus.reset();
	}

	static void install(Minecraft mc) {
		original = mc.player.input;
		mc.player.input = IN;
	}

	static void release(Minecraft mc) {
		IN.fwd = IN.left = 0; IN.jump = IN.sprint = IN.sneak = false;
		walkTo = null;
		if (original != null && mc.player != null) mc.player.input = original;   // the keyboard works again
	}

	/** The scene is over: name every order that never got done. */
	static void finish() {
		walkOver("the scene ended");
		if (mineAt != null || digLeft > 0) Director.problem("mine '" + mineId + "' wasn't finished when the scene ended");
		if (attackWait >= 0) Director.problem("attack '" + attackId + "' never landed: the scene ended");
		Menus.finish();
	}

	/** A walk stops before it arrived. Changing course on the way is normal; being stuck, or cut off by the end, is a problem. */
	private static void walkOver(String why) {
		if (walkTo == null || (walkStuck < 20 && !Director.sceneDone)) return;
		var p = Minecraft.getInstance().player;
		if (p == null) return;
		Director.problem("walk '" + walkId + "' never arrived: " + Director.r3(Math.hypot(walkTo[0] - p.getX(), walkTo[2] - p.getZ()))
			+ " blocks short when " + why + (walkStuck >= 20 ? " (stuck against something)" : ""));
	}

	/** Logs an event from the client thread: the log is kept on the server's. */
	static void log(Minecraft mc, String name, Map<String, Object> extra) {
		var server = mc.getSingleplayerServer();
		if (server != null) server.execute(() -> Director.event(name, Director.serverT, extra));
	}

	/** Turns the head to a point (world coordinates) and keeps it there. */
	static void lookAt(double x, double y, double z, double speed) {
		lookPoint = new double[]{x, y, z}; lookEntityType = null; lookYaw = null; lookPitch = null;
		omega = speed; lookPath = false;
		var p = Minecraft.getInstance().player;
		aimHead(headingTo(p.position(), x, z), -Math.toDegrees(Math.atan2(y - p.getEyeY(), Math.hypot(x - p.getX(), z - p.getZ()))), speed);
	}

	/** Degrees between where the head is and where it wants to be. */
	static double offTarget() { return Math.hypot(tYaw - yaw, tPitch - pitch); }

	static double[] world(double[] rel) {
		double[] o = Director.origin;
		return new double[]{o[0] + rel[0], o[1] + rel[1], o[2] + rel[2]};
	}

	private static double headingTo(Vec3 from, double x, double z) {
		return Math.toDegrees(Math.atan2(-(x - from.x), z - from.z));
	}

	private static void aimHead(double y, double p, double w) {
		while (y - yaw > 180) y -= 360;
		while (y - yaw < -180) y += 360;
		tYaw = y; tPitch = Math.max(-89, Math.min(89, p)); omega = w;
	}

	private static Entity nearest(Minecraft mc, String type, double range) {
		Entity best = null; double bd = range * range;
		var one = Director.uuidOf(type);   // a cast member or a label: only that one will do
		if (one == null) type = Plan.typeId(type);
		for (Entity e : mc.level.entitiesForRendering()) {
			if (e == mc.player || !e.isAlive()) continue;
			if (one != null ? !one.equals(e.getUUID()) : !BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString().equals(type)) continue;
			double d = e.distanceToSqr(mc.player);
			if (d < bd) { bd = d; best = e; }
		}
		return best;
	}

	/** Client thread, end of every client tick once the stage is set. */
	static void tick(Minecraft mc) {
		LocalPlayer p = mc.player;
		if (p.input != IN) { original = p.input; p.input = IN; }   // staging in another dimension gives the client a new player
		if (!headInit) { yaw = tYaw = p.getYRot(); pitch = tPitch = p.getXRot(); headInit = true; }
		int t = Director.serverT;
		if (Director.sceneRequested && t >= 0 && !Director.sceneDone) {
			for (Plan.Action a : Director.plan.actions) {
				if (a.started || a.who != null) continue;   // "who": a cast member's action, not this player's
				int due = a.due();
				if (due < 0 || due > t) continue;
				a.started = true;
				start(mc, a, t);
			}
		}
		Menus.tick(mc);
		perform(mc, Math.max(0, t));
	}

	private static void start(Minecraft mc, Plan.Action a, int t) {
		JsonObject o = a.args;
		String id = a.id != null ? a.id : a.kind;
		if (Menus.handles(a.kind)) { Menus.start(mc, a, id); return; }
		switch (a.kind) {
			case "walk", "sprint" -> {
				walkOver("the next walk began");
				walkTo = world(Plan.vec(o.get("to")));
				walkSprint = a.kind.equals("sprint") || (o.has("sprint") && o.get("sprint").getAsBoolean());
				walkSpeed = o.has("speed") ? o.get("speed").getAsDouble() : 1.0;
				walkWithin = o.has("within") ? o.get("within").getAsDouble() : 0.25;
				lookPath = !o.has("look") || o.get("look").getAsString().equals("path");
				walkId = id; walkBest = Double.MAX_VALUE; walkStuck = 0;
			}
			case "stop" -> { walkOver("it was told to stop"); walkTo = null; IN.fwd = IN.left = 0; IN.sprint = false; }
			case "look" -> {
				lookPoint = null; lookEntityType = null; lookYaw = null; lookPitch = null;
				if (o.has("at")) lookPoint = world(Plan.vec(o.get("at")));
				else if (o.has("entity")) lookEntityType = o.get("entity").getAsString();
				else if (o.has("target")) lookEntityType = o.get("target").getAsString();
				else { lookYaw = o.has("yaw") ? o.get("yaw").getAsFloat() : (float) yaw; lookPitch = o.has("pitch") ? o.get("pitch").getAsFloat() : 0f; }
				omega = o.has("speed") ? o.get("speed").getAsDouble() : 8;
				lookPath = false;
			}
			case "jump" -> jumpNow = true;
			case "mine" -> {   // break one block the real way: aim, hold attack, the cracks grow at the tool's real speed
				double[] w = world(Plan.vec(o.get("at")));
				mineAt = net.minecraft.core.BlockPos.containing(w[0], w[1], w[2]);
				mineId = id; mining = false;
				return;   // logged when the block breaks
			}
			case "dig" -> {    // dig straight down n blocks, dropping onto each next one
				digLeft = o.has("n") ? o.get("n").getAsInt() : 1;
				mineId = id; walkTo = null; lookPoint = null; lookEntityType = null;
				aimHead(yaw, 88, 10);
				return;
			}
			case "sneak" -> IN.sneak = !o.has("on") || o.get("on").getAsBoolean();
			case "attack" -> {
				attackType = o.has("target") ? o.get("target").getAsString() : o.has("entity") ? o.get("entity").getAsString() : "creeper";
				attackRange = o.has("range") ? o.get("range").getAsDouble() : 4.5;
				attackWait = 0; attackId = id;
				return;   // logged when the hit lands (or misses)
			}
			case "use" -> {
				if (o.has("at")) {
					double[] b = world(Plan.vec(o.get("at")));
					BlockPos bp = BlockPos.containing(b[0], b[1], b[2]);
					var hit = new BlockHitResult(new Vec3(bp.getX() + 0.5, bp.getY() + 1.0, bp.getZ() + 0.5), Direction.UP, bp, false);
					var done = mc.gameMode.useItemOn(mc.player, InteractionHand.MAIN_HAND, hit);
					// like the real game: when the block doesn't take the click (buckets, food, pearls), the item itself is
					// used. A bucket looks along the player's eyes, so aim exactly at the block for that one call.
					if (!done.consumesAction()) {
						Vec3 eye = mc.player.getEyePosition(), to = hit.getLocation();
						double dx = to.x - eye.x, dy = to.y - eye.y, dz = to.z - eye.z;
						float y0 = mc.player.getYRot(), x0 = mc.player.getXRot();
						mc.player.setYRot((float) Math.toDegrees(Math.atan2(-dx, dz)));
						mc.player.setXRot((float) -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz))));
						mc.gameMode.useItem(mc.player, InteractionHand.MAIN_HAND);
						mc.player.setYRot(y0);
						mc.player.setXRot(x0);
					}
				} else {
					mc.gameMode.useItem(mc.player, InteractionHand.MAIN_HAND);
				}
				mc.player.swing(InteractionHand.MAIN_HAND, mc.player.getMainHandItem().getAttackAnimation(), true);
			}
			case "swing" -> mc.player.swing(InteractionHand.MAIN_HAND, mc.player.getMainHandItem().getAttackAnimation(), true);   // arm swing only
			case "slot" -> {   // select a hotbar slot (0-8), like scrolling or pressing 1-9
				int n = o.has("n") ? o.get("n").getAsInt() : 0;
				mc.player.getInventory().setSelectedSlot(n);
				if (mc.getConnection() != null)
					mc.getConnection().send(new net.minecraft.network.protocol.game.ServerboundSetCarriedItemPacket(n));
			}
			case "gamemode" -> {
				String m = o.has("mode") ? o.get("mode").getAsString() : "survival";
				var server = mc.getSingleplayerServer();
				server.execute(() -> Director.cmd(server, "gamemode " + m + " @a"));
			}
			default -> { Director.problem("unknown action \"" + a.kind + "\""); return; }
		}
		final int tt = t;
		var server = mc.getSingleplayerServer();
		server.execute(() -> Director.event(id, tt, Map.of("action", a.kind)));
	}

	private static void perform(Minecraft mc, int t) {
		LocalPlayer p = mc.player;
		Vec3 pos = p.position();
		IN.jump = false;
		if (jumpNow && p.onGround()) { IN.jump = true; jumpNow = false; }

		// where the head wants to be
		if (lookPoint != null) {
			double dx = lookPoint[0] - pos.x, dy = lookPoint[1] - p.getEyeY(), dz = lookPoint[2] - pos.z;
			aimHead(headingTo(pos, lookPoint[0], lookPoint[2]), -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz))), omega);
		} else if (lookEntityType != null) {
			Entity e = nearest(mc, lookEntityType, 64);
			if (e != null) {
				double dx = e.getX() - pos.x, dy = e.getY() + e.getBbHeight() * 0.7 - p.getEyeY(), dz = e.getZ() - pos.z;
				aimHead(headingTo(pos, e.getX(), e.getZ()), -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz))), omega);
			}
		} else if (lookYaw != null) {
			aimHead(lookYaw, lookPitch, omega);
		}

		// walking
		if (walkTo != null) {
			double dist = Math.hypot(walkTo[0] - pos.x, walkTo[2] - pos.z);
			double heading = headingTo(pos, walkTo[0], walkTo[2]);
			if (dist < walkBest - 0.05) { walkBest = dist; walkStuck = 0; } else walkStuck++;
			if (lookPath && dist > 0.8) aimHead(heading, 6, 9);
			if (dist < walkWithin) {
				IN.fwd = IN.left = 0; IN.sprint = false;
				String id = walkId;
				walkTo = null;
				var server = mc.getSingleplayerServer();
				server.execute(() -> Director.event(id + ".arrived", Director.serverT, null));
			} else {
				double rel = Math.toRadians(heading - p.getYRot());
				double speed = walkSpeed * Math.min(1.0, Math.max(0.3, (dist - walkWithin * 0.5) / 1.4));   // ease into the stop
				IN.fwd = (float) (Math.cos(rel) * speed);
				IN.left = (float) (-Math.sin(rel) * speed);
				IN.sprint = walkSprint && dist > 2.0;
				if (p.horizontalCollision && p.onGround()) IN.jump = true;   // step up a block like a real player
			}
		}

		// mining (and digging down)
		if (digLeft > 0 && mineAt == null && p.onGround()) {
			var below = p.blockPosition().below();
			if (!mc.level.getBlockState(below).isAir()) { mineAt = below; digLeft--; mining = false; }
		}
		if (mineAt != null) {
			if (mc.level.getBlockState(mineAt).isAir()) {
				if (mc.gameMode.isDestroying()) mc.gameMode.stopDestroyBlock();
				String id = mineId; var at = mineAt;
				mineAt = null; mining = false;
				var server = mc.getSingleplayerServer();
				server.execute(() -> Director.event(id + ".mined", Director.serverT, Map.of("block", at.getX() + "," + at.getY() + "," + at.getZ())));
			} else {
				double cx = mineAt.getX() + 0.5, cy = mineAt.getY() + 0.5, cz = mineAt.getZ() + 0.5;
				double dx = cx - pos.x, dy = cy - p.getEyeY(), dz = cz - pos.z;
				aimHead(headingTo(pos, cx, cz), -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz))), 14);
				var dir = p.getEyeY() > mineAt.getY() + 1 ? net.minecraft.core.Direction.UP
					: p.getEyeY() < mineAt.getY() ? net.minecraft.core.Direction.DOWN
					: net.minecraft.core.Direction.getApproximateNearest(pos.x - cx, 0, pos.z - cz);
				if (!mining) { mc.gameMode.startDestroyBlock(mineAt, dir); mining = true; }
				else mc.gameMode.continueDestroyBlock(mineAt, dir);
				p.swing(InteractionHand.MAIN_HAND, p.getMainHandItem().getAttackAnimation(), true);
			}
		}

		// attack: turn to the target quickly, hit when facing it (or after 8 ticks regardless)
		if (attackWait >= 0) {
			Entity e = nearest(mc, attackType, attackRange);
			if (e == null) {
				String id = attackId; attackWait = -1;
				Director.problem("attack '" + id + "' missed: no " + attackType.replace("minecraft:", "") + " within " + attackRange + " blocks");
				var server = mc.getSingleplayerServer();
				server.execute(() -> Director.event(id + ".miss", Director.serverT, Map.of("why", "nothing in range")));
			} else {
				double dx = e.getX() - pos.x, dy = e.getY() + e.getBbHeight() * 0.6 - p.getEyeY(), dz = e.getZ() - pos.z;
				double h = headingTo(pos, e.getX(), e.getZ());
				aimHead(h, -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz))), 16);
				double off = Math.abs(((h - yaw) % 360 + 540) % 360 - 180);
				if (off < 15 || attackWait >= 8) {
					mc.gameMode.attack(p, e);
					p.swing(InteractionHand.MAIN_HAND, p.getMainHandItem().getAttackAnimation(), true);
					String id = attackId; double d = Math.sqrt(e.distanceToSqr(p));
					attackWait = -1;
					var server = mc.getSingleplayerServer();
					server.execute(() -> Director.event(id, Director.serverT, Map.of("action", "attack", "dist", Director.r3(d))));
				} else attackWait++;
			}
		}

		// head spring: 4 sub-steps per tick, critically damped
		for (int i = 0; i < 4; i++) {
			double dt = 0.0125;
			yawV += (omega * omega * (tYaw - yaw) - 2 * omega * yawV) * dt;
			pitchV += (omega * omega * (tPitch - pitch) - 2 * omega * pitchV) * dt;
			yaw += yawV * dt; pitch += pitchV * dt;
		}
		// a little idle sway so a standing player doesn't look frozen (it fades out while a menu is open)
		sway += ((Menus.open(mc) ? 0 : 1) - sway) * 0.3;
		double s = t / 20.0;
		float y = (float) (yaw + sway * (0.8 * Math.sin(2 * Math.PI * s / 3.1) + 0.4 * Math.sin(2 * Math.PI * s / 1.6 + 1.0)));
		float pt = (float) Math.max(-89, Math.min(89, pitch + sway * 0.6 * Math.sin(2 * Math.PI * s / 2.6 + 2.0)));
		p.setYRot(y); p.setYHeadRot(y); p.setXRot(pt);
	}
}
