package dev.sceneengine;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.mojang.authlib.GameProfile;
import com.mojang.brigadier.StringReader;
import io.netty.channel.ChannelFutureListener;
import net.minecraft.commands.arguments.item.ItemParser;
import net.minecraft.core.component.DataComponents;
import net.minecraft.network.Connection;
import net.minecraft.network.DisconnectionDetails;
import net.minecraft.network.protocol.Packet;
import net.minecraft.network.protocol.PacketFlow;
import net.minecraft.network.protocol.game.ClientboundPlayerInfoUpdatePacket;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ClientInformation;
import net.minecraft.server.level.ParticleStatus;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.network.CommonListenerCookie;
import net.minecraft.server.network.ServerGamePacketListenerImpl;
import net.minecraft.util.Mth;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.entity.HumanoidArm;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.Pose;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.player.ChatVisiblity;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.component.DyedItemColor;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.gamerules.GameRules;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.scores.PlayerTeam;
import net.minecraft.world.scores.Scoreboard;
import net.minecraft.world.scores.Team;
import net.minecraft.world.scores.TeamColor;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Random;
import java.util.Set;
import java.util.UUID;

/**
 * The plan's "cast": more players who act. Each one is a real server-side player without a client: the server sends it to
 * the filming client like anyone else on a server, so it walks, swings, gets hurt and is recorded the normal way. Its
 * "keyboard" is steer(): the game's own physics do the rest (speed, steps, jumps, falls, water, knockback).
 *
 * They are never in the server's player list, so "@a" in a plan still means the main player alone, nothing of them is
 * saved with the world, and nobody "joins" in the chat. Commands reach a member with @e[tag=<id>]. Everything here runs
 * on the server thread.
 */
final class Cast {
	static final Map<String, Member> MEMBERS = new LinkedHashMap<>();
	private static final List<Duel> DUELS = new ArrayList<>();
	private static boolean logged = false;

	static void reset() { MEMBERS.clear(); DUELS.clear(); logged = false; }

	/** Two players (or a member and a mob) at each other's throats. */
	static final class Duel {
		String id, a, b, winner;
		int until = -1;
		double x, z, radius;   // they stay round this spot, so they stay in the picture
		double knockback;      // 1 = the game's, which throws two sprinting players 5 to 10 blocks apart
	}

	/** A connection with nobody on the other end. */
	private static final class NoClient extends Connection {
		NoClient() { super(PacketFlow.SERVERBOUND); }
		@Override public boolean isConnected() { return true; }
		@Override public void send(Packet<?> p, ChannelFutureListener l, boolean flush) { }
		@Override public void flushChannel() { }
	}

	/** Every skin layer on (hat, jacket, sleeves): the default is none, which cuts half of most skins away. */
	private static ClientInformation looks() {
		return new ClientInformation("en_us", 2, ChatVisiblity.HIDDEN, false, 0x7F, HumanoidArm.RIGHT, false, false, ParticleStatus.MINIMAL);
	}

	static final class Member extends ServerPlayer {
		final String id;
		private final Random rnd;
		private float floor = 0;      // health it can't be hit below (the winner of a duel)
		private double thrown = 1;    // how much of the knockback it takes (a duel's "knockback")
		private Pose held;            // "!pose": instead of the one the game works out

		// head spring, like the main player's
		private double yaw, pitch, yawV, pitchV, tYaw, tPitch, omega = 8;
		private double[] lookPoint; private String lookAt; private Float lookYaw; private float lookPitch;

		// current orders
		private double[] walkTo; private String walkId; private boolean walkSprint, lookPath; private double walkSpeed, walkWithin, walkBest; private int walked, stuck;
		private String attackAt, attackId; private double attackRange; private int attackWait;
		private boolean sneak, jump;
		private int side = 1, rollAt = 0, hopAt = 0, hitAt = -1; private double press = 0;   // duel footwork

		Member(MinecraftServer s, ServerLevel l, Plan.CastMember c) {
			super(s, l, new GameProfile(c.uuid, c.name), looks());
			id = c.id;
			rnd = new Random((Director.plan.name + "/" + id).hashCode());   // the same fight every take
			new ServerGamePacketListenerImpl(s, new NoClient(), this, new CommonListenerCookie(getGameProfile(), 0, looks(), false)) {
				// the game waits up to 3 seconds for a client to say it has loaded, and makes the player invulnerable until then
				@Override public boolean hasClientLoaded() { return true; }
				@Override public void disconnect(DisconnectionDetails d) { }
			};
			getAdvancements().clearTriggers();   // no "Kor has made the advancement" over a pov shot
			// off the locator bar, which would replace the XP bar in the main player's HUD
			getAttribute(Attributes.WAYPOINT_TRANSMIT_RANGE).setBaseValue(0);
			getAttribute(Attributes.WAYPOINT_RECEIVE_RANGE).setBaseValue(0);
			addTag(id);
		}

		/** The world ticks players only halfway: the other half (doTick) normally runs when their client's packets come in. */
		@Override public void tick() {
			if (tickCount % 10 == 0) level().getChunkSource().move(this);
			super.tick();
			doTick();
			getFoodData().setFoodLevel(17);   // enough to sprint, not enough to heal between the hits
			getFoodData().setSaturation(0);
		}

		/** No client decides where this player is: the server does, falls and knockback included. */
		@Override public boolean isClientAuthoritative() { return false; }

		/** The normal way tells the player's client about the knockback and takes it back on the server. */
		@Override protected void markHurt() { needsSync = true; }

		@Override public void knockback(double power, double x, double z, DamageSource src, float damage, boolean effect) {
			super.knockback(power * thrown, x, z, src, damage, effect);
		}

		/** Asked for sweeps and spear charges; the normal answer is what the client last sent. */
		@Override public Vec3 getKnownMovement() { return new Vec3(getX() - xo, getY() - yo, getZ() - zo); }

		@Override public void setHealth(float h) {
			super.setHealth(floor > 0 && h < floor && h < getHealth() ? Math.min(getHealth(), floor) : h);
		}

		@Override protected void updatePlayerPose() { if (held == null) super.updatePlayerPose(); else setPose(held); }

		void hold(Pose p) { held = p == Pose.STANDING ? null : p; }

		/** Turned from outside ("!face", "!path"): the head stays there. */
		void face(float y) {
			yaw = tYaw = y; yawV = 0; lookPoint = null; lookAt = null; lookYaw = null;
			setYRot(y); setYHeadRot(y); setYBodyRot(y);
		}

		double yawTo(double x, double z) { return Math.toDegrees(Math.atan2(-(x - getX()), z - getZ())); }

		private void aim(double y, double p, double w) {
			while (y - yaw > 180) y -= 360;
			while (y - yaw < -180) y += 360;
			tYaw = y; tPitch = Math.max(-89, Math.min(89, p)); omega = w;
		}

		private void aimAt(double x, double y, double z, double w) {
			aim(yawTo(x, z), -Math.toDegrees(Math.atan2(y - getEyeY(), Math.hypot(x - getX(), z - getZ()))), w);
		}

		private void aimAt(Entity e, double w) {
			aimAt(e.getX(), e instanceof Player ? e.getEyeY() - 0.15 : e.getY() + e.getBbHeight() * 0.7, e.getZ(), w);
		}

		/** How far off target the head is, in degrees. */
		private double off(Entity e) { return Math.abs(Mth.wrapDegrees(yawTo(e.getX(), e.getZ()) - yaw)); }

		/** Eye to the nearest point of the target's body, which is what the 3 block reach of a hit is measured by. */
		private double reach(Entity e) { return Math.sqrt(e.getBoundingBox().distanceToSqr(getEyePosition())); }

		private void strike(Entity e) {
			attack(e);
			swing(InteractionHand.MAIN_HAND, getMainHandItem().getAttackAnimation(), true);
		}

		void start(ServerLevel l, Plan.Action a, String aid, int t) {
			JsonObject o = a.args;
			if (!isAlive()) { Director.problem("'" + aid + "': " + id + " is dead and can't " + a.kind); return; }
			switch (a.kind) {
				case "walk", "sprint" -> {
					walkOver("the next walk began", false);
					leaveDuel(t);
					walkTo = Actor.world(Plan.vec(o.get("to")));
					walkSprint = a.kind.equals("sprint") || o.has("sprint") && o.get("sprint").getAsBoolean();
					walkSpeed = o.has("speed") ? o.get("speed").getAsDouble() : 1;
					walkWithin = o.has("within") ? o.get("within").getAsDouble() : 0.25;
					lookPath = !o.has("look") || o.get("look").getAsString().equals("path");
					walkId = aid; walkBest = Double.MAX_VALUE; walked = stuck = 0;
				}
				case "stop" -> { walkOver("it was told to stop", false); walkTo = null; attackAt = null; leaveDuel(t); }
				case "look" -> {
					lookPoint = null; lookAt = null; lookYaw = null; lookPath = false;
					omega = o.has("speed") ? o.get("speed").getAsDouble() : 8;
					String who = o.has("entity") ? o.get("entity").getAsString() : o.has("target") ? o.get("target").getAsString()
						: o.has("id") && !o.has("at") && !o.has("yaw") && !o.has("pitch") && MEMBERS.containsKey(o.get("id").getAsString()) ? o.get("id").getAsString() : null;
					if (o.has("at")) lookPoint = Actor.world(Plan.vec(o.get("at")));
					else if (who != null) {
						if (find(l, who, this) == null) Director.problem("look '" + aid + "': nothing here matches '" + who + "'");
						lookAt = who;
					} else { lookYaw = o.has("yaw") ? o.get("yaw").getAsFloat() : (float) yaw; lookPitch = o.has("pitch") ? o.get("pitch").getAsFloat() : 0; }
				}
				case "jump" -> jump = true;
				case "sneak" -> sneak = !o.has("on") || o.get("on").getAsBoolean();
				case "swing" -> swing(InteractionHand.MAIN_HAND, getMainHandItem().getAttackAnimation(), true);
				case "attack" -> {
					if (attackAt != null) Director.problem("attack '" + attackId + "' never landed: the next one began");
					attackAt = o.has("target") ? o.get("target").getAsString() : o.has("entity") ? o.get("entity").getAsString() : "player";
					attackRange = o.has("range") ? o.get("range").getAsDouble() : 3;
					attackId = aid; attackWait = 0;
					return;   // logged when the hit lands (or misses)
				}
				case "duel" -> {
					String foe = o.has("with") ? o.get("with").getAsString() : null;
					Entity e = foe == null ? null : find(l, foe, this);
					if (e == null || e == this) { Director.problem("duel '" + aid + "': " + (foe == null ? "it needs \"with\"" : "nothing here matches '" + foe + "'")); return; }
					walkTo = null; attackAt = null;
					if (MEMBERS.get(foe) instanceof Member m) { m.walkTo = null; m.attackAt = null; }
					Duel d = new Duel();
					d.id = aid; d.a = id; d.b = foe;
					d.winner = o.has("winner") ? o.get("winner").getAsString() : null;
					if (d.winner != null && !d.winner.equals(d.a) && !d.winner.equals(d.b)) { Director.problem("duel '" + aid + "': the winner '" + d.winner + "' isn't in it"); d.winner = null; }
					if (o.has("until")) d.until = o.get("until").getAsInt();
					d.knockback = o.has("knockback") ? o.get("knockback").getAsDouble() : 0.5;
					d.radius = o.has("radius") ? o.get("radius").getAsDouble() : 3;
					d.x = (getX() + e.getX()) / 2; d.z = (getZ() + e.getZ()) / 2;
					DUELS.add(d);
				}
				default -> { Director.problem("a cast member can't \"" + a.kind + "\" ('" + aid + "' of " + id + ")"); return; }
			}
			Director.event(aid, t, Map.of("action", a.kind, "who", id));
		}

		private void leaveDuel(int t) {
			for (Duel d : new ArrayList<>(DUELS)) if (d.a.equals(id) || d.b.equals(id)) over(d, "nobody", t);
		}

		/** A walk stops before it arrived: a problem if it was stuck, or cut off by the end of the scene. */
		private void walkOver(String why, boolean end) {
			if (walkTo == null || stuck < 20 && !end) return;
			Director.problem("walk '" + walkId + "' of " + id + " never arrived: " + Director.r3(Math.hypot(walkTo[0] - getX(), walkTo[2] - getZ()))
				+ " blocks short when " + why + (stuck >= 20 ? " (stuck against something)" : ""));
		}

		/** Presses this player's keys for the next game tick. */
		void steer(ServerLevel l, int t) {
			setJumping(false);
			if (!isAlive()) { xxa = zza = 0; return; }
			double wx = 0, wz = 0;      // where to, in world directions; the length (0..1) is how hard
			boolean run = false, hop = jump && onGround();
			if (hop) jump = false;

			// where the head wants to be
			Entity seen = lookAt == null ? null : find(l, lookAt, this);
			if (lookPoint != null) aimAt(lookPoint[0], lookPoint[1], lookPoint[2], omega);
			else if (seen != null) aimAt(seen, omega);
			else if (lookYaw != null) aim(lookYaw, lookPitch, omega);

			Duel d = null; Entity foe = null;
			for (Duel q : DUELS) if (q.a.equals(id) || q.b.equals(id)) { d = q; foe = find(l, q.a.equals(id) ? q.b : q.a, this); break; }
			if (foe != null) {
				double[] w = fight(l, d, foe, t);
				wx = w[0]; wz = w[1]; run = w[2] > 0; hop |= w[3] > 0;
			} else if (walkTo != null) {
				double dx = walkTo[0] - getX(), dz = walkTo[2] - getZ(), dist = Math.hypot(dx, dz);
				if (dist < walkBest - 0.05) { walkBest = dist; stuck = 0; } else stuck++;
				if (dist < walkWithin) {
					walkTo = null;
					Director.event(walkId + ".arrived", t, null);
				} else {
					double heading = yawTo(walkTo[0], walkTo[2]);
					if (lookPath && dist > 0.8) aim(heading, 6, 9);
					double k = walkSpeed * Math.min(1, 0.4 + 0.15 * walked++) * Math.min(1, Math.max(0.3, (dist - walkWithin * 0.5) / 1.4));   // ease in and out
					if (lookPath) k *= Math.max(0.25, Math.cos(Math.toRadians(Mth.wrapDegrees(heading - yaw))));   // turn round first, then go
					wx = dx / dist * k; wz = dz / dist * k;
					run = walkSprint && dist > 2;
				}
			}

			if (attackAt != null) {
				Entity e = find(l, attackAt, this);
				double r = e == null ? 0 : reach(e);
				if (e != null) aimAt(e, 16);
				// a swing with a full cooldown and the head on target; an axe takes over a second to recover
				if (e != null && r <= attackRange && (off(e) < 20 && getAttackStrengthScale(0.5f) > 0.9f || attackWait >= 30)) {
					String aid = attackId, at = attackAt;
					attackAt = null;
					strike(e);
					Director.event(aid, t, Map.of("action", "attack", "who", id, "target", at, "dist", Director.r3(r)));
				} else if (e == null || ++attackWait > 30) {
					Director.problem("attack '" + attackId + "' of " + id + " missed: " + (e == null ? "nothing here matches '" + attackAt + "'"
						: attackAt + " is " + Director.r3(r) + " blocks away, a hit reaches " + attackRange));
					Director.event(attackId + ".miss", t, Map.of("why", e == null ? "no target" : "out of reach"));
					attackAt = null;
				}
			}

			// head spring: 4 sub-steps per tick, critically damped (the same as Actor's)
			for (int i = 0; i < 4; i++) {
				double dt = 0.0125;
				yawV += (omega * omega * (tYaw - yaw) - 2 * omega * yawV) * dt;
				pitchV += (omega * omega * (tPitch - pitch) - 2 * omega * pitchV) * dt;
				yaw += yawV * dt; pitch += pitchV * dt;
			}
			double s = t / 20.0 + (id.hashCode() & 63);   // idle sway, everyone in their own rhythm
			float y = (float) (yaw + 0.8 * Math.sin(2 * Math.PI * s / 3.1) + 0.4 * Math.sin(2 * Math.PI * s / 1.6));
			setYRot(y); setYHeadRot(y);
			setXRot((float) Math.max(-89, Math.min(89, pitch + 0.6 * Math.sin(2 * Math.PI * s / 2.6))));

			double[] in = keys(wx, wz, y);
			double push = Math.hypot(wx, wz);
			setShiftKeyDown(sneak);
			setSprinting(run && !sneak && push > 0.7 && in[0] > 0.5 * push);   // nobody sprints sideways
			double slow = sneak ? getAttributeValue(Attributes.SNEAKING_SPEED) : 1;
			zza = (float) (in[0] * slow); xxa = (float) (in[1] * slow);
			if (push > 0.2 && !sneak) hop |= stepUp(l, wx / push, wz / push, isSprinting() ? 0.8 : 0.55);
			setJumping(hop || isInWater() && push > 0);   // swims with its head up
		}

		/** A whole block in the way with room on top of it: jump, a little before touching it like a person does. (Slabs and
		 *  stairs need no jump, and a wall two high is a wall.) */
		private boolean stepUp(ServerLevel l, double ux, double uz, double ahead) {
			if (!onGround()) return false;
			AABB b = getBoundingBox();
			for (double k : new double[]{0.15, ahead}) {
				AABB there = b.move(ux * k, 0, uz * k);
				if (!l.noCollision(this, there.move(0, maxUpStep() + 0.01, 0)) && l.noCollision(this, there.move(0, 1.15, 0))
					&& l.noCollision(this, b.move(0, 1.15, 0))) return true;
			}
			return false;
		}

		/** Footwork of a duel: close in, circle, back off, hop, and hit when the arm is ready. {x, z, run, hop} */
		private double[] fight(ServerLevel l, Duel d, Entity foe, int t) {
			double dx = foe.getX() - getX(), dz = foe.getZ() - getZ(), dist = Math.max(0.001, Math.hypot(dx, dz)), ux = dx / dist, uz = dz / dist;
			aimAt(foe, 13);
			if (t >= rollAt) {   // a new idea every second or so
				rollAt = t + 9 + rnd.nextInt(18);
				if (rnd.nextInt(3) > 0) side = -side;
				press = -0.35 + rnd.nextDouble() * 1.0;
			}
			double fwd = dist > 2.9 ? 1 : dist < 1.6 ? -0.7 : press, across = dist > 5 ? 0 : 0.75 * side;
			double wx = ux * fwd - uz * across, wz = uz * fwd + ux * across;
			double cx = d.x - getX(), cz = d.z - getZ(), out = Math.hypot(cx, cz);
			if (out > d.radius) { double pull = Math.min(1.5, (out - d.radius) * 0.6); wx += cx / out * pull; wz += cz / out * pull; }
			double len = Math.hypot(wx, wz);
			if (len > 1) { wx /= len; wz /= len; }
			if (onGround() && len > 0.05 && cliff(l, wx, wz)) {
				side = -side; rollAt = t + 15;
				wx = out > 0.5 ? cx / out * 0.6 : 0; wz = out > 0.5 ? cz / out * 0.6 : 0;
				if (cliff(l, wx, wz)) wx = wz = 0;
			}
			if (hopAt == 0) hopAt = t + 10 + rnd.nextInt(30);
			boolean hop = t >= hopAt && onGround() && dist < 5;
			if (hop) hopAt = t + 24 + rnd.nextInt(45);
			if (reach(foe) <= 3 && off(foe) < 25 && getAttackStrengthScale(0.5f) > 0.95f) {
				if (hitAt < 0) hitAt = t + rnd.nextInt(5);   // nobody hits on the exact tick they could
				if (t >= hitAt) { hitAt = -1; strike(foe); }
			}
			return new double[]{wx, wz, dist > 3.4 && fwd > 0.5 ? 1 : 0, hop ? 1 : 0};
		}

		/** More than two blocks down, a step ahead. */
		private boolean cliff(ServerLevel l, double wx, double wz) {
			return l.noCollision(this, getBoundingBox().move(wx * 0.9, -0.05, wz * 0.9).expandTowards(0, -2, 0));
		}
	}

	/** A push in world directions as {forward, left} for a player turned to yaw. */
	static double[] keys(double wx, double wz, double yaw) {
		double r = Math.toRadians(yaw), s = Math.sin(r), c = Math.cos(r);
		return new double[]{-wx * s + wz * c, wx * c + wz * s};
	}

	/** Anything a plan can name: "player", a cast id, a label, a type (the nearest one to "from"). Only while it's alive. */
	static Entity find(ServerLevel l, String sel, Entity from) {
		if (sel.equals("player")) { ServerPlayer p = Director.mainPlayer(l.getServer()); return p != null && p.isAlive() ? p : null; }
		Member m = MEMBERS.get(sel);
		if (m != null) return m.isAlive() ? m : null;
		return Specials.targets(l, sel).stream().min(Comparator.comparingDouble(e -> from == null ? 0 : e.distanceToSqr(from))).orElse(null);
	}

	/** Puts everyone on their mark, dressed. Before the plan's setup commands, so those can reach them (@e[tag=<id>]). */
	static void stage(MinecraftServer s, ServerLevel l) {
		MEMBERS.clear();
		if (Director.plan.cast.isEmpty()) return;
		l.getGameRules().set(GameRules.PVP, true, s);   // a map can have it off
		boolean tags = false;
		for (Plan.CastMember c : Director.plan.cast) {
			Member m = new Member(s, l, c);
			double[] p = Actor.world(c.pos);
			float yaw = c.yaw != null ? c.yaw : 0;
			if (c.face != null) { double[] f = Actor.world(c.face); yaw = (float) Math.toDegrees(Math.atan2(-(f[0] - p[0]), f[2] - p[2])); }
			m.snapTo(p[0], p[1], p[2], yaw, 0);
			m.face(yaw);
			if (c.health != 20) m.getAttribute(Attributes.MAX_HEALTH).setBaseValue(c.health);
			dress(s, m, c.gear);
			m.setHealth(c.health);
			team(s, c.name, c.team, c.team != null ? "team_" + c.team : "cast_" + c.id, c.nametag);
			tags |= c.nametag;
			// the filming client has to know a player's profile before it can show them
			s.getPlayerList().broadcastAll(ClientboundPlayerInfoUpdatePacket.createPlayerInitializing(List.of(m)));
			l.addNewPlayer(m);
			m.setGameMode(GameType.SURVIVAL);
			MEMBERS.put(c.id, m);
		}
		// name tags are on for the whole export then (FlashbackBridge): not over the main player
		ServerPlayer sp = Director.mainPlayer(s);
		if (tags && sp != null) team(s, sp.getGameProfile().name(), null, "main", false);
		SceneEngine.LOG.info("SceneEngine: cast on stage: {}", MEMBERS.keySet());
	}

	/** Name tags are a team's business, so tagged and untagged members of one plan team are in two of the game's. */
	private static void team(MinecraftServer s, String name, String color, String team, boolean tag) {
		Scoreboard b = s.getScoreboard();
		String n = "scene_" + team + (tag ? "_tag" : "");
		PlayerTeam pt = b.getPlayerTeam(n);
		if (pt == null) pt = b.addPlayerTeam(n);
		pt.setNameTagVisibility(tag ? Team.Visibility.ALWAYS : Team.Visibility.NEVER);
		pt.setDeathMessageVisibility(Team.Visibility.NEVER);   // no chat lines over a pov shot
		pt.setAllowFriendlyFire(true);
		if (color != null) pt.setColor(Optional.ofNullable(TeamColor.byName(color.toLowerCase(Locale.ROOT))));
		b.addPlayerToTeam(name, pt);
	}

	private static void dress(MinecraftServer s, Member m, JsonObject gear) {
		if (gear == null) return;
		for (var g : gear.entrySet()) {
			try { m.setItemSlot(EquipmentSlot.byName(g.getKey()), item(s, g.getValue())); }
			catch (Exception e) { Director.problem("gear of " + m.id + ": \"" + g.getKey() + "\": " + g.getValue() + ": " + e.getMessage()); }
		}
	}

	/** "iron_sword", with components like in /give ("iron_sword[enchantments={sharpness:3}]"), or {"id", "color": "#RRGGBB"}. */
	private static ItemStack item(MinecraftServer s, JsonElement e) throws Exception {
		JsonObject o = e.isJsonObject() ? e.getAsJsonObject() : null;
		ItemStack st = new ItemParser(s.registryAccess()).parse(new StringReader(o != null ? o.get("id").getAsString() : e.getAsString())).createItemStack(1);
		if (o != null && o.has("color")) st.set(DataComponents.DYED_COLOR, new DyedItemColor(Integer.parseInt(o.get("color").getAsString().replace("#", ""), 16)));
		return st;
	}

	/** One scene tick: new orders, then everyone's keys. */
	static void tick(MinecraftServer s, int t) {
		ServerLevel l = Director.level(s);
		if (!logged) { logged = true; for (Member m : MEMBERS.values()) Director.track(m, m.id, t); }
		for (Plan.Action a : Director.plan.actions) {
			if (a.started || a.who == null) continue;
			int due = a.due();
			if (due < 0 || due > t) continue;
			a.started = true;
			Member m = MEMBERS.get(a.who);
			String aid = a.id != null ? a.id : a.who + "." + a.kind;
			if (m == null) Director.problem("'" + aid + "': there is no cast member '" + a.who + "'");
			else try { m.start(l, a, aid, t); }   // this is the server thread: a mistake in one order must not take the game down
			catch (RuntimeException e) { Director.problem("'" + aid + "': can't " + a.kind + ": " + e); }
		}
		for (Duel d : new ArrayList<>(DUELS)) {
			boolean a = find(l, d.a, null) != null, b = find(l, d.b, MEMBERS.get(d.a)) != null;
			if (!a || !b) over(d, a ? d.a : b ? d.b : "nobody", t);
			else if (d.until >= 0 && t >= d.until) over(d, "nobody", t);
		}
		for (Member m : MEMBERS.values()) {
			m.floor = 0; m.thrown = 1;
			for (Duel d : DUELS) {
				if (m.id.equals(d.winner)) m.floor = 3;
				if (d.a.equals(m.id) || d.b.equals(m.id)) m.thrown = d.knockback;
			}
			m.steer(l, t);
		}
	}

	private static void over(Duel d, String winner, int t) {
		if (!DUELS.remove(d)) return;
		Director.event(d.id + ".end", t, Map.of("winner", winner));
		if (d.winner != null && !d.winner.equals(winner)) undecided(d, "at t = " + t);
	}

	private static void undecided(Duel d, String when) {
		Director.problem("duel '" + d.id + "': " + (d.a.equals(d.winner) ? d.b : d.a) + " was still standing " + when + ", so " + d.winner
			+ " didn't win: give it more time, a better weapon or the other one less health");
	}

	/** Everyone's row in log.json, like any watched entity. */
	static void log(ServerPlayer main, int t, Set<UUID> seen) {
		for (Member m : MEMBERS.values()) if (m.isAlive()) { seen.add(m.getUUID()); Director.logRow(m, m.id, main, t); }
	}

	/** The scene is over: name every order that never got done. */
	static void finish() {
		for (Member m : MEMBERS.values()) {
			m.walkOver("the scene ended", true);
			if (m.attackAt != null) Director.problem("attack '" + m.attackId + "' of " + m.id + " never landed: the scene ended");
			m.xxa = m.zza = 0; m.setJumping(false); m.setSprinting(false);   // the tail is still recorded
		}
		for (Duel d : DUELS) if (d.winner != null) undecided(d, "when the scene ended");
		DUELS.clear();
	}
}
