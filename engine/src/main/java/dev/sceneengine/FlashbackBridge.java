package dev.sceneengine;

import com.moulberry.flashback.Flashback;
import com.moulberry.flashback.combo_options.AudioCodec;
import com.moulberry.flashback.combo_options.ExportProjection;
import com.moulberry.flashback.combo_options.VideoCodec;
import com.moulberry.flashback.combo_options.VideoContainer;
import com.moulberry.flashback.exporting.ExportJob;
import com.moulberry.flashback.exporting.ExportSettings;
import com.moulberry.flashback.state.EditorState;
import com.moulberry.flashback.state.EditorStateManager;
import net.minecraft.client.Minecraft;
import net.minecraft.world.phys.Vec3;

import java.nio.file.Path;

/**
 * The only class that touches Flashback. Flashback is used through its public classes, never bundled or changed;
 * this class is only loaded when Flashback is installed.
 */
final class FlashbackBridge {
	static void startRecording() {
		Flashback.getConfig().recordingControls.quicksave = true;   // save straight into flashback/replays, no dialog
		// what the player sees goes into the replay for pov cameras: hotbar, XP, health, open menus and the mouse
		// (0.50.0's name for it; it used to be recordHotbar, for the hotbar and XP alone)
		Flashback.getConfig().recording.recordFirstPerson = true;
		Flashback.getConfig().recording.localPlayerUpdatesPerSecond = 60;   // smooth head turns in first person (20 = one per tick)
		Flashback.startRecordingReplay();
	}

	static void finishRecording() { Flashback.finishRecordingReplay(); }

	static void openReplay(Path zip) { Flashback.openReplayWorld(zip); }

	static Path replayFolder() { return Flashback.getReplayFolder(); }

	static boolean inReplay() { return Flashback.isInReplay(); }

	static boolean exporting() { return Flashback.EXPORT_JOB != null; }

	static boolean editorReady() { return EditorStateManager.getCurrent() != null; }

	/** One camera keyframe: replay tick, eye position, yaw, pitch, optional fov. */
	record Key(int tick, Vec3 eye, float yaw, float pitch, Float fov, float roll) {}

	/** Export with a moving camera: the keys become a smooth camera track (and fov track) on a copy of the editor state. */
	static void exportMoving(Path output, java.util.List<Key> keys, int start, int end, int w, int h, int fps) {
		EditorState state = EditorStateManager.getCurrent().copy();
		long stamp = state.acquireWrite();
		try {
			var scene = state.getCurrentScene(stamp);
			scene.keyframeTracks.clear();
			var cam = new com.moulberry.flashback.state.KeyframeTrack(com.moulberry.flashback.keyframe.types.CameraKeyframeType.INSTANCE);
			var fovTrack = new com.moulberry.flashback.state.KeyframeTrack(com.moulberry.flashback.keyframe.types.FOVKeyframeType.INSTANCE);
			for (Key k : keys) {
				// like the fixed camera, a camera keyframe is placed at the feet; the eye sits 1.62 above it
				cam.keyframesByTick.put(k.tick(), new com.moulberry.flashback.keyframe.impl.CameraKeyframe(
					new org.joml.Vector3d(k.eye().x, k.eye().y - 1.62, k.eye().z), k.yaw(), k.pitch(), k.roll(),
					com.moulberry.flashback.keyframe.interpolation.InterpolationType.SMOOTH));
				if (k.fov() != null) fovTrack.keyframesByTick.put(k.tick(), new com.moulberry.flashback.keyframe.impl.FOVKeyframe(k.fov(),
					com.moulberry.flashback.keyframe.interpolation.InterpolationType.SMOOTH));
			}
			scene.keyframeTracks.add(cam);
			if (!fovTrack.keyframesByTick.isEmpty()) scene.keyframeTracks.add(fovTrack);
		} finally {
			state.release(stamp);
		}
		Key k0 = keys.get(0);
		run(output, state, k0.eye().subtract(0, 1.62, 0), k0.yaw(), k0.pitch(), start, end, w, h, fps, true);
	}

	/** First person through the recorded player's eyes, with the game's own HUD drawn (hotbar, XP bar, durability). */
	static void exportPov(Path output, int start, int end, int w, int h, int fps) {
		Minecraft mc = Minecraft.getInstance();
		var server = mc.getSingleplayerServer();
		if (server instanceof com.moulberry.flashback.playback.ReplayServer rs) {
			server.execute(() -> {
				net.minecraft.world.entity.Entity target = null;   // the recorded player, in whichever dimension the scene was filmed
				for (var lv : rs.getAllLevels()) { target = lv.getEntity(rs.getLocalPlayerId()); if (target != null) break; }
				for (var viewer : rs.getReplayViewers()) if (target != null) viewer.setCamera(target);
				SceneEngine.LOG.info("SceneEngine: pov camera on {}", target);
			});
		}
		EditorState state = EditorStateManager.getCurrent().copyWithoutKeyframes();
		var p = mc.player;
		run(output, state, p.position(), p.getYRot(), p.getXRot(), start, end, w, h, fps, false);
	}

	/** Back to the free camera after a pov export. */
	static void endPov() {
		var server = Minecraft.getInstance().getSingleplayerServer();
		if (server instanceof com.moulberry.flashback.playback.ReplayServer rs)
			server.execute(() -> { for (var viewer : rs.getReplayViewers()) viewer.setCamera(viewer); });
		Minecraft mc = Minecraft.getInstance();
		if (mc.player != null) mc.setCameraEntity(mc.player);
	}

	/** Export replay ticks [start, end] from a fixed camera at `pos` turned to (yaw, pitch). */
	static void exportFixed(Path output, Vec3 pos, float yaw, float pitch, int start, int end, int w, int h, int fps) {
		run(output, EditorStateManager.getCurrent().copyWithoutKeyframes(), pos, yaw, pitch, start, end, w, h, fps, true);
	}

	private static void run(Path output, EditorState state, Vec3 pos, float yaw, float pitch, int start, int end, int w, int h, int fps, boolean noGui) {
		Minecraft mc = Minecraft.getInstance();
		state.replayVisuals.overrideTimeOfDay = Director.plan.exportTimeOfDay;   // -1 = as recorded
		state.replayVisuals.showHotbar = true;
		state.replayVisuals.renderNametags = Director.plan.cast.stream().anyMatch(c -> c.nametag);   // no "Actor" tag over the player
		String[] enc = VideoCodec.H264.getEncoders();
		ExportSettings settings = new ExportSettings("scene-engine", state, pos, yaw, pitch, w, h, start, end,
			ExportProjection.PERSPECTIVE, 1.0f, fps, false, false,
			VideoContainer.MP4, VideoCodec.H264, enc.length > 0 ? enc[0] : null, 20_000_000, false, false, noGui,
			false, AudioCodec.AAC, output, null);
		SceneEngine.LOG.info("SceneEngine: exporting replay ticks {}-{} from {} yaw {} pitch {} to {}", start, end, pos, yaw, pitch, output);
		if (noGui && mc.player != null) { mc.player.setPos(pos); mc.player.setYRot(yaw); mc.player.setXRot(pitch); }
		Flashback.EXPORT_JOB = new ExportJob(settings);
	}
}
