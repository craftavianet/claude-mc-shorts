package dev.sceneengine;

import net.fabricmc.api.ClientModInitializer;
import net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents;
import net.fabricmc.fabric.api.entity.event.v1.ServerLivingEntityEvents;
import net.fabricmc.fabric.api.event.lifecycle.v1.ServerTickEvents;
import net.fabricmc.loader.api.FabricLoader;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.nio.file.Path;

/**
 * Entry point. Does nothing unless the game is started with -Dscene.plan=<plan.json>:
 *   -Dscene.mode=record (default): make a fresh flat world, stage the plan, record it with Flashback, write log.json, quit
 *   -Dscene.mode=export          : open the recorded replay, export each plan camera to an MP4, quit
 *   -Dscene.out=<folder>         : where log.json and the exports go (default run/scenes/<plan name>)
 */
public final class SceneEngine implements ClientModInitializer {
	public static final Logger LOG = LoggerFactory.getLogger("SceneEngine");

	private static boolean prepared;

	/**
	 * A fresh game folder has none of the settings a recorder needs. Set them once, the first time the game reaches a
	 * menu: keep running in the background, sound off on the speakers (exports still carry game sound), and skip the
	 * first-launch accessibility screen so the inbox finds the title screen.
	 */
	static void prepareGame(net.minecraft.client.Minecraft mc) {
		if (prepared || mc.gui.screen() == null) return;
		prepared = true;
		var o = mc.options;
		o.pauseOnLostFocus = false;
		o.onboardAccessibility = false;
		o.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MASTER).set(0.0);
		o.getSoundSourceOptionInstance(net.minecraft.sounds.SoundSource.MUSIC).set(0.0);
		o.save();
		if (mc.gui.screen() instanceof net.minecraft.client.gui.screens.AccessibilityOnboardingScreen)
			mc.gui.setScreen(new net.minecraft.client.gui.screens.TitleScreen());
		LOG.info("SceneEngine: game settings prepared (no pause in background, speakers muted)");
	}

	@Override
	public void onInitializeClient() {
		MacAwake.begin();
		ClientTickEvents.END_CLIENT_TICK.register(SceneEngine::prepareGame);
		ClientTickEvents.END_CLIENT_TICK.register(InputLock::tick);    // keyboard and mouse off while filming
		ServerLivingEntityEvents.AFTER_DAMAGE.register((e, src, base, taken, blocked) -> Director.onHurt(e, src, taken));
		ServerLivingEntityEvents.AFTER_DEATH.register(Director::onDeath);
		String planPath = System.getProperty("scene.plan");
		if (planPath == null || planPath.isBlank()) {
			// watch-folder mode: run every plan dropped into <game dir>/scene-engine/inbox/
			try {
				boolean flashback = FabricLoader.getInstance().isModLoaded("flashback");
				Inbox.init(flashback);
				Director.watchMode = true;
				Director.flashback = flashback;
				ClientTickEvents.END_CLIENT_TICK.register(Inbox::tick);
				ServerTickEvents.END_SERVER_TICK.register(Director::serverTick);
			} catch (Exception e) {
				LOG.error("SceneEngine: could not start the inbox watcher", e);
			}
			return;
		}
		try {
			Plan plan = Plan.load(Path.of(planPath));
			String mode = System.getProperty("scene.mode", "record");
			String outProp = System.getProperty("scene.out");
			Path out = outProp != null && !outProp.isBlank() ? Path.of(outProp)
				: FabricLoader.getInstance().getGameDir().resolve("scenes").resolve(plan.name);
			boolean flashback = FabricLoader.getInstance().isModLoaded("flashback");
			if (!flashback) LOG.warn("SceneEngine: Flashback is not installed: the scene will run and be logged, but not recorded");
			Director.init(plan, mode, out, flashback);
			ClientTickEvents.END_CLIENT_TICK.register(Director::clientTick);
			ServerTickEvents.END_SERVER_TICK.register(Director::serverTick);
			LOG.info("SceneEngine: plan '{}' ({} events, {} actions, length {}), mode {}, out {}",
				plan.name, plan.events.size(), plan.actions.size(), plan.length, mode, out);
		} catch (Exception e) {
			LOG.error("SceneEngine: could not read plan {}", planPath, e);
		}
	}
}
