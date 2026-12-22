package dev.sceneengine;

import com.google.gson.JsonObject;
import net.minecraft.client.Minecraft;
import net.minecraft.world.phys.Vec3;

import java.nio.file.Files;
import java.nio.file.Path;

/**
 * Export mode: opens the recorded replay and renders each plan camera as a fixed shot (one MP4 per camera) covering
 * the scene from a little before t = 0 to the end. Moving cameras are a later step (see README).
 */
final class Exporter {
	private static int next = 0, startedAt = -1;
	private static boolean running = false;
	private static JsonObject log;
	private static Integer savedFov = null;
	private static Double savedMaster = null, savedMusic = null;
	private static Integer savedGui = null;
	private static boolean povActive = false;
	private static int resumeAt = 0;
	private static java.util.List<Plan.Camera> cams = null;

	/** Replay tick of scene tick t, from the log's player rows (extrapolated past either end). */
	static int recOf(com.google.gson.JsonArray rows, int t) {
		if (rows.isEmpty()) return t + 20;
		var first = rows.get(0).getAsJsonArray(); var last = rows.get(rows.size() - 1).getAsJsonArray();
		if (t <= first.get(0).getAsInt()) return first.get(1).getAsInt() - (first.get(0).getAsInt() - t);
		if (t >= last.get(0).getAsInt()) return last.get(1).getAsInt() + (t - last.get(0).getAsInt());
		for (var r : rows) { var a = r.getAsJsonArray(); if (a.get(0).getAsInt() == t) return a.get(1).getAsInt(); }
		return t + 20;
	}

	/** Scene tick -> replay tick for camera keys. The logged replay tick jitters by +-1 (client and server tick at
	 *  slightly different moments), so mapping each key through its own row puts keys meant to be 2 ticks apart
	 *  1 or 3 ticks apart, and the camera lurches fast-slow. Use the median offset of the rows around t instead:
	 *  steady spacing, and still follows real drift if the game fell behind during the recording. */
	static int recSmooth(com.google.gson.JsonArray rows, int t) {
		if (rows.isEmpty()) return t + 20;
		var offs = new java.util.ArrayList<Integer>();
		for (var r : rows) {
			var a = r.getAsJsonArray(); int rt = a.get(0).getAsInt();
			if (Math.abs(rt - t) <= 10) offs.add(a.get(1).getAsInt() - rt);
		}
		if (offs.isEmpty()) return recOf(rows, t);
		java.util.Collections.sort(offs);
		return t + offs.get(offs.size() / 2);
	}

	static void reset() { next = 0; startedAt = -1; running = false; log = null; cams = null; povActive = false; resumeAt = 0; }

	static void open() {
		try {
			String r = System.getProperty("scene.replay");
			Path zip = r != null && !r.isBlank() ? Path.of(r) : Director.out.resolve("replay.zip");
			log = Director.readLog();
			Path cj = Director.out.resolve("cameras.json");
			if (Files.exists(cj)) {
				cams = new java.util.ArrayList<>();
				var arr = com.google.gson.JsonParser.parseString(Files.readString(cj)).getAsJsonArray();
				for (int i = 0; i < arr.size(); i++) cams.add(Plan.camera(arr.get(i).getAsJsonObject(), i));
				SceneEngine.LOG.info("SceneEngine: {} cameras from {}", cams.size(), cj);
			}
			SceneEngine.LOG.info("SceneEngine: opening replay {}", zip);
			FlashbackBridge.openReplay(zip);
		} catch (Exception e) {
			SceneEngine.LOG.error("SceneEngine: could not open the replay", e);
			Director.quit(Minecraft.getInstance(), "export failed");
		}
	}

	static void tick(Minecraft mc, int ticks) throws Exception {
		if (!FlashbackBridge.inReplay() || !FlashbackBridge.editorReady()) return;
		if (!povActive && !mc.gui.hud.isHidden()) mc.gui.hud.toggle();   // no HUD, except in a pov export
		if (ticks < 100) return;   // let the replay's chunks load
		if (ticks < resumeAt) return;   // the camera is switching back from a pov export
		if (running) {
			if (FlashbackBridge.exporting()) return;
			running = false;
			if (povActive) {
				povActive = false;
				FlashbackBridge.endPov();
				resumeAt = ticks + 20;
				if (savedGui != null) mc.options.guiScale().set(savedGui);
				if (!mc.gui.hud.isHidden()) mc.gui.hud.toggle();
			}
		}
		if (cams == null) cams = Director.plan.cameras;
		for (Plan.Camera fc : cams) if (fc.framed) {
			SceneEngine.LOG.error("SceneEngine: camera '{}' is a \"frame\" camera that hasn't been worked out: export with tools/scene.py (it runs tools/frame_cameras.py)", fc.name);
			Director.quit(mc, "export failed: frame camera " + fc.name + " not worked out");
			return;
		}
		Plan plan = Director.plan;
		if (next >= cams.size()) {
			if (savedFov != null) mc.options.fov().set(savedFov);
			if (savedGui != null) mc.options.guiScale().set(savedGui);
			if (savedMaster != null) {
				mc.options.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MASTER).set(savedMaster);
				mc.options.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MUSIC).set(savedMusic);
			}
			Director.quit(mc, "exports done");
			return;
		}
		Plan.Camera c = cams.get(next++);
		var o = log.getAsJsonArray("origin");
		double ox = o.get(0).getAsDouble(), oy = o.get(1).getAsDouble(), oz = o.get(2).getAsDouble();
		int lead = log.get("lead").getAsInt(), length = log.get("length").getAsInt();
		var rows = log.getAsJsonObject("player").getAsJsonArray("rows");
		int lastRec = rows.isEmpty() ? lead + length : rows.get(rows.size() - 1).getAsJsonArray().get(1).getAsInt();
		int start = c.from != null ? recOf(rows, c.from) : Math.max(0, lead - 10);
		int end = c.to != null ? recOf(rows, c.to) : lastRec + 10;   // to the last logged tick (the start can settle late)
		Files.createDirectories(Director.out);
		Path file = Director.out.resolve(c.name + ".mp4");
		Files.deleteIfExists(file);
		// game sound goes into the export, not the speakers: master up and music off only while exporting
		var master = mc.options.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MASTER);
		var music = mc.options.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MUSIC);
		if (savedMaster == null) { savedMaster = master.get(); savedMusic = music.get(); }
		master.set(1.0); music.set(0.0);
		if (savedFov == null) savedFov = mc.options.fov().get();
		if (savedGui == null) savedGui = mc.options.guiScale().get();
		mc.options.fov().set(c.fov != null ? c.fov : savedFov);
		if (c.pov) {
			// Flashback 0.50 reads the hotbar and XP in a new form and skips the old one ("problems" came with it)
			if (!log.has("problems")) SceneEngine.LOG.warn("SceneEngine: camera '{}': this replay is from an older engine, its hotbar and XP bar will be empty in a pov export. Record it again for a full HUD", c.name);
			// first person with the real HUD: show the HUD for this export and size it for a vertical video
			if (mc.gui.hud.isHidden()) mc.gui.hud.toggle();
			mc.options.guiScale().set(c.guiScale != null ? c.guiScale : 5);
			mc.resizeGui();   // apply the new HUD scale now
			FlashbackBridge.exportPov(file, start, end, c.width != null ? c.width : plan.exportWidth, c.height != null ? c.height : plan.exportHeight, c.fps != null ? c.fps : plan.exportFps);
			povActive = true;
		} else if (!c.keys.isEmpty()) {
			var keys = new java.util.ArrayList<FlashbackBridge.Key>();
			for (Plan.Key k : c.keys) {
				double dx = k.look[0] - k.pos[0], dy = k.look[1] - k.pos[1], dz = k.look[2] - k.pos[2];
				float yaw = (float) Math.toDegrees(Math.atan2(-dx, dz));
				float pitch = (float) -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz)));
				keys.add(new FlashbackBridge.Key(recSmooth(rows, k.t), new Vec3(ox + k.pos[0], oy + k.pos[1], oz + k.pos[2]), yaw, pitch, k.fov, k.roll));
			}
			// unwrap yaw so the camera turns the short way between keys
			for (int i = 1; i < keys.size(); i++) {
				var a = keys.get(i - 1); var b = keys.get(i); float y = b.yaw();
				while (y - a.yaw() > 180) y -= 360;
				while (y - a.yaw() < -180) y += 360;
				keys.set(i, new FlashbackBridge.Key(b.tick(), b.eye(), y, b.pitch(), b.fov(), b.roll()));
			}
			// hold the first and last key over the whole export range (before the first key the camera is undefined)
			var k0 = keys.get(0); var kn = keys.get(keys.size() - 1);
			if (k0.tick() > start) keys.add(0, new FlashbackBridge.Key(start, k0.eye(), k0.yaw(), k0.pitch(), k0.fov(), k0.roll()));
			if (kn.tick() < end) keys.add(new FlashbackBridge.Key(end, kn.eye(), kn.yaw(), kn.pitch(), kn.fov(), kn.roll()));
			FlashbackBridge.exportMoving(file, keys, start, end, c.width != null ? c.width : plan.exportWidth, c.height != null ? c.height : plan.exportHeight, c.fps != null ? c.fps : plan.exportFps);
		} else {
			// plan "pos" is where the camera's EYE is; Flashback's export camera takes the feet of its spectator player,
			// whose eye sits getEyeHeight() (1.62) above them
			double eye = mc.player != null ? mc.player.getEyeHeight() : 1.62;
			Vec3 pos = new Vec3(ox + c.pos[0], oy + c.pos[1] - eye, oz + c.pos[2]);
			double dx = c.look[0] - c.pos[0], dy = c.look[1] - c.pos[1], dz = c.look[2] - c.pos[2];
			float yaw = (float) Math.toDegrees(Math.atan2(-dx, dz));
			float pitch = (float) -Math.toDegrees(Math.atan2(dy, Math.hypot(dx, dz)));
			FlashbackBridge.exportFixed(file, pos, yaw, pitch, start, end, c.width != null ? c.width : plan.exportWidth, c.height != null ? c.height : plan.exportHeight, c.fps != null ? c.fps : plan.exportFps);
		}
		running = true;
		startedAt = ticks;
	}
}
