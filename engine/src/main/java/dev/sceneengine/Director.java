package dev.sceneengine;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.screens.AlertScreen;
import net.minecraft.client.gui.screens.BackupConfirmScreen;
import net.minecraft.client.gui.screens.ConfirmScreen;
import net.minecraft.client.gui.screens.DatapackLoadFailureScreen;
import net.minecraft.client.gui.screens.DisconnectedScreen;
import net.minecraft.client.gui.screens.FileFixerAbortedScreen;
import net.minecraft.client.gui.screens.NoticeWithLinkScreen;
import net.minecraft.client.gui.screens.RecoverWorldDataScreen;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.gui.screens.worldselection.CreateWorldScreen;
import net.minecraft.client.gui.screens.worldselection.PresetEditor;
import net.minecraft.client.gui.screens.worldselection.WorldCreationUiState;
import net.minecraft.core.HolderSet;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.network.chat.CommonComponents;
import net.minecraft.network.chat.Component;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.monster.Creeper;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.gamerules.GameRules;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.flat.FlatLayerInfo;
import net.minecraft.world.level.levelgen.flat.FlatLevelGeneratorSettings;
import net.minecraft.world.level.levelgen.presets.WorldPresets;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Stream;

/**
 * Runs one plan from start to finish. The client thread drives the lifecycle (menu -> world -> stage -> record -> quit)
 * and the player's input; the server thread runs the scene clock, the plan's commands and the log, so event spacing is
 * steady even when the client's frame rate wobbles.
 */
final class Director {
	static Plan plan;
	static String mode;
	static Path out;
	static boolean flashback;

	// ---- shared between threads -----------------------------------------------------------------------------------
	static volatile boolean sceneRequested = false;  // client -> server: start the clock at the next server tick
	static volatile boolean sceneDone = false;       // server -> client: t passed plan.length
	static volatile int serverT = -1;                // last scene tick the server finished
	static volatile int recTick = -1;                // client ticks since recording started (= Flashback replay tick)
	static volatile double[] origin = null;          // stage origin in world coordinates (set on the server)
	private static final Map<String, Integer> FIRST = new ConcurrentHashMap<>();
	private static final List<JsonObject> EVENT_LOG = java.util.Collections.synchronizedList(new ArrayList<>());
	/** What went wrong, for log.json: each text once, with the scene tick it first happened at (-1 = while staging). */
	private static final Map<String, Integer> PROBLEMS = new LinkedHashMap<>();
	private static volatile String stageError = null;   // server -> client: staging failed, end the run

	// ---- client state ---------------------------------------------------------------------------------------------
	private static int menuTicks = 0, ticks = -1, recStartedAt = -1, doneAt = -1, stagedAt = -1;
	private static Integer savedFps = null;
	private static boolean worldRequested = false, worldConfigured = false, staged = false, quitting = false;
	private static Screen lastScreen = null;   // "world" stage: the screen in the way, and since when
	private static int screenTicks = 0, titleTicks = 0;
	private static int chunksSeen = -1, chunksSteady = 0;

	static boolean watchMode = false;   // runs plans from the inbox folder instead of quitting the game when done

	static void init(Plan p, String m, Path o, boolean fb) {
		plan = p; mode = m; out = o; flashback = fb;
		Props.reset(p);
		Specials.reset();
		Cast.reset();
		SkinBook.reset();
		WorldRules.apply(p.worldRules);
	}

	/** Watch mode: clear everything from the last run and set up the next one (a record or an export). */
	static void reset(Plan p, String m, Path o) {
		plan = p; mode = m; out = o;
		sceneRequested = false; sceneDone = false; serverT = -1; recTick = -1; origin = null;
		FIRST.clear(); EVENT_LOG.clear();
		synchronized (PROBLEMS) { PROBLEMS.clear(); }
		stageError = null; lastScreen = null; screenTicks = 0; titleTicks = 0; chunksSeen = -1; chunksSteady = 0;
		menuTicks = 0; ticks = -1; recStartedAt = -1; doneAt = -1; stagedAt = -1; savedFps = null;
		worldRequested = false; worldConfigured = false; staged = false; quitting = false;
		sceneT = 0; settle = 0;
		synchronized (PLAYER_ROWS) { while (!PLAYER_ROWS.isEmpty()) PLAYER_ROWS.remove(0); }
		synchronized (ENTITY_LOGS) { ENTITY_LOGS.clear(); }
		LABELS.clear(); LAST_DIR.clear(); TYPE_COUNT.clear(); GONE.clear(); LAST_HP.clear();
		Actor.reset();
		Exporter.reset();
		Props.reset(p);
		Specials.reset();
		Cast.reset();
		SkinBook.reset();
		WorldRules.apply(p.worldRules);
	}

	static Integer firstTick(String name) { return name == null ? null : FIRST.get(name); }

	/** Records a named moment: first time per name goes into the trigger table, every time into the log. */
	static void event(String name, int t, Map<String, Object> extra) {
		FIRST.putIfAbsent(name, t);
		JsonObject e = new JsonObject();
		e.addProperty("t", t);
		e.addProperty("rec", recTick);
		e.addProperty("name", name);
		if (extra != null) extra.forEach((k, v) -> {
			if (v instanceof Number n) e.addProperty(k, n);
			else e.addProperty(k, String.valueOf(v));
		});
		EVENT_LOG.add(e);
		SceneEngine.LOG.info("SceneEngine: t={} rec={} {}{}", t, recTick, name, extra == null ? "" : " " + extra);
	}

	/** Something the plan asked for didn't work. Goes to the game log and, once per text, into log.json's "problems". */
	static void problem(String what) {
		SceneEngine.LOG.warn("SceneEngine: problem: {}", what);
		synchronized (PROBLEMS) { PROBLEMS.putIfAbsent(what, sceneRequested ? Math.max(0, serverT) : -1); }
	}

	// =================================================================================================================
	// client thread
	// =================================================================================================================
	static void clientTick(Minecraft mc) {
		try {
			if (mc.player == null || mc.level == null) { menu(mc); return; }
			ticks++;
			if (mode.equals("export")) { Exporter.tick(mc, ticks); return; }
			recordTick(mc);
		} catch (Exception e) {
			SceneEngine.LOG.error("SceneEngine: failed", e);
			quit(mc, "error: " + e);
		}
	}

	private static void menu(Minecraft mc) {
		ticks = -1;
		menuTicks++;
		if (mc.gui.screen() instanceof TitleScreen && !worldRequested && menuTicks > 40) {
			worldRequested = true;
			if (mode.equals("export")) { Exporter.open(); return; }
			Path dir = mc.getLevelSource().getLevelPath(plan.world);
			if (plan.stageType.equals("world")) {   // the copy scene.py made: opened as it is, never deleted or created here
				if (!Files.isRegularFile(dir.resolve("level.dat"))) {
					quit(mc, "failed: there is no copy of the map at saves/" + plan.world + " (tools/scene.py makes it from stage.save)");
					return;
				}
				SceneEngine.LOG.info("SceneEngine: opening the map copy '{}'", plan.world);
				mc.createWorldOpenFlows().openWorld(plan.world, () -> SceneEngine.LOG.warn("SceneEngine: opening '{}' was cancelled", plan.world));
				return;
			}
			if (Files.exists(dir)) {
				try (Stream<Path> s = Files.walk(dir)) {
					s.sorted(Comparator.reverseOrder()).forEach(f -> f.toFile().delete());
				} catch (Exception e) { SceneEngine.LOG.warn("SceneEngine: could not delete old world {}: {}", dir, e.toString()); }
				SceneEngine.LOG.info("SceneEngine: deleted old world {}", plan.world);
			}
			CreateWorldScreen.openFresh(mc, () -> mc.gui.setScreen(new TitleScreen()));
		}
		if (worldRequested && mode.equals("record") && plan.stageType.equals("world")) { passScreens(mc); return; }
		if (mc.gui.screen() instanceof CreateWorldScreen cws && menuTicks % 20 == 0) {
			WorldCreationUiState ui = cws.getUiState();
			if (!worldConfigured) {
				worldConfigured = true;
				ui.setName(plan.world);
				ui.setSeed(plan.seed);
				ui.setGameMode(WorldCreationUiState.SelectedGameMode.SURVIVAL);
				ui.setAllowCommands(true);
				ui.setGenerateStructures(plan.structures);
				ui.setBonusChest(false);
				// no natural spawns from the first tick: only what the plan summons is in the scene
				GameRules gr = ui.getGameRules();
				for (var r : List.of(GameRules.SPAWN_MOBS, GameRules.SPAWN_MONSTERS, GameRules.SPAWN_PATROLS,
						GameRules.SPAWN_PHANTOMS, GameRules.SPAWN_WANDERING_TRADERS, GameRules.SPAWN_WARDENS))
					gr.set(r, false, null);
				ui.setGameRules(gr);
				if (plan.stageType.equals("natural")) {
					SceneEngine.LOG.info("SceneEngine: creating natural world '{}' (seed '{}')", plan.world, plan.seed);
					return;
				}
				// superflat: bedrock, 3 dirt, grass, plains, no structures
				ui.getNormalPresetList().stream().filter(e -> e.preset().is(WorldPresets.FLAT)).findFirst().ifPresent(ui::setWorldType);
				var reg = ui.getSettings().worldgenLoadContext();
				var def = FlatLevelGeneratorSettings.getDefault(reg.lookupOrThrow(Registries.BIOME),
					reg.lookupOrThrow(Registries.STRUCTURE_SET), reg.lookupOrThrow(Registries.PLACED_FEATURE));
				var flat = def.withBiomeAndLayers(List.of(new FlatLayerInfo(1, Blocks.BEDROCK), new FlatLayerInfo(3, Blocks.DIRT),
					new FlatLayerInfo(1, Blocks.GRASS_BLOCK)), Optional.of(HolderSet.direct(List.of())), def.getBiome());
				ui.updateDimensions(PresetEditor.flatWorldConfigurator(flat));
				SceneEngine.LOG.info("SceneEngine: creating flat world '{}'", plan.world);
				return;   // press Create on the next pass, after the screen has taken the settings
			}
			cws.children().stream().filter(c -> c instanceof Button b && b.getMessage().getString().contains("Create New World"))
				.findFirst().ifPresent(b -> ((Button) b).onPress(null));
		}
	}

	/** Opening a map can stop at a question. Go on without a backup (it's only a copy) and after an upgrade; anything
	 *  that means the map can't load ends the run with the screen's own words. */
	private static void passScreens(Minecraft mc) {
		Screen sc = mc.gui.screen();
		if (sc != lastScreen) { lastScreen = sc; screenTicks = 0; return; }
		if (sc == null || ++screenTicks != 5) {   // a moment for the screen to build its buttons, then once
			// back at the title screen without a world: the game gave up on it (locked, or the server failed to start)
			if (sc instanceof TitleScreen && ++titleTicks > 100) quit(mc, "failed: the map copy '" + plan.world + "' didn't open (the reason is in the game log)");
			return;
		}
		String title = sc.getTitle().getString();
		if (sc instanceof BackupConfirmScreen) {
			SceneEngine.LOG.info("SceneEngine: '{}': going on without a backup, this is a copy", title);
			press(sc, Component.translatable("selectWorld.backupJoinSkipButton"));
		} else if (sc instanceof ConfirmScreen) {   // upgraded, low disk space, or the map's resource pack didn't load
			SceneEngine.LOG.info("SceneEngine: '{}': going on", title);
			if (!press(sc, CommonComponents.GUI_YES, CommonComponents.GUI_CONTINUE, CommonComponents.GUI_PROCEED))
				quit(mc, "failed: the map copy stopped at \"" + title + "\"");
		} else if (sc instanceof DatapackLoadFailureScreen || sc instanceof AlertScreen || sc instanceof RecoverWorldDataScreen
				|| sc instanceof FileFixerAbortedScreen || sc instanceof NoticeWithLinkScreen || sc instanceof DisconnectedScreen) {
			String why = sc instanceof DatapackLoadFailureScreen ? "its data packs don't load in this Minecraft version (remove them from a copy of the map, or update them)"
				: "\"" + sc.getNarrationMessage().getString().replace('\n', ' ') + "\"";
			press(sc, CommonComponents.GUI_BACK, CommonComponents.GUI_TO_TITLE, CommonComponents.GUI_CANCEL, CommonComponents.GUI_OK);   // lets go of the save
			mc.gui.setScreen(new TitleScreen());
			quit(mc, "failed: the map copy '" + plan.world + "' can't be opened: " + why);
		}
	}

	/** Presses the first button that carries one of these texts. */
	private static boolean press(Screen sc, Component... texts) {
		for (Component t : texts) for (var c : sc.children())
			if (c instanceof Button b && b.getMessage().getString().equals(t.getString())) { b.onPress(null); return true; }
		return false;
	}

	/** A real map takes longer to reach the client than a flat one: true once no new chunk has come in for a second and
	 *  all of them are drawn (or after 20 seconds). The replay starts from what the client has by then. */
	private static boolean mapLoaded(Minecraft mc) {
		int n = mc.level.getChunkSource().getLoadedChunksCount();
		chunksSteady = n == chunksSeen ? chunksSteady + 1 : 0;
		chunksSeen = n;
		return chunksSteady >= 20 && mc.levelRenderer.hasRenderedAllSections() || ticks >= stagedAt + plan.warmup + 400;
	}

	private static final int STAGE_AT = 20;

	private static void recordTick(Minecraft mc) {
		MinecraftServer server = mc.getSingleplayerServer();
		if (server == null) return;
		if (stageError != null) { quit(mc, "error: staging failed: " + stageError); return; }
		if (ticks < STAGE_AT && plan.stageType.equals("world")) {
			if (ticks == 1) server.execute(() -> noSpawns(server));   // at once: a map keeps its own game rules, and mobs would spawn before the stage is set
			if (ticks % 8 == 5 && mc.player.isDeadOrDying()) mc.player.respawn();   // the map was saved with a dead player
		}
		if (ticks == STAGE_AT) {
			UUID id = mc.player.getUUID();
			server.execute(() -> {
				try { stage(server, server.getPlayerList().getPlayer(id)); }
				catch (Exception e) { SceneEngine.LOG.error("SceneEngine: staging failed", e); stageError = e.toString(); }
			});
		}
		if (!staged && origin != null) {
			staged = true;
			stagedAt = ticks;
			Actor.install(mc);
		}
		if (staged && recStartedAt < 0 && ticks >= stagedAt + plan.warmup   // counted from when staging finished (a natural world can take 15 s)
				&& (!plan.stageType.equals("world") || mapLoaded(mc))) {
			recStartedAt = ticks;
			savedFps = mc.options.framerateLimit().get();
			// a low frame rate frees CPU for the server thread. Flashback samples the player's own movement once per frame
			// (60 a second at most), and only a first-person camera shows the difference
			mc.options.framerateLimit().set(plan.cameras.stream().anyMatch(c -> c.pov) ? 60 : 30);
			if (flashback) FlashbackBridge.startRecording();
			SceneEngine.LOG.info("SceneEngine: recording started{}", flashback ? "" : " (no Flashback: log only)");
		}
		if (recStartedAt >= 0) recTick = ticks - recStartedAt;
		if (recStartedAt >= 0 && recTick == plan.lead) sceneRequested = true;
		if (staged && ticks >= stagedAt + 10) Actor.tick(mc);   // +10: the teleport has reached the client
		if (sceneDone && doneAt < 0) { doneAt = ticks; Actor.finish(); Actor.release(mc); }
		if (doneAt >= 0 && ticks == doneAt + plan.tail) {
			if (flashback) FlashbackBridge.finishRecording();
			if (savedFps != null) mc.options.framerateLimit().set(savedFps);
			writeLog();
			SceneEngine.LOG.info("SceneEngine: recording finished at rec tick {}", recTick);
		}
		if (doneAt >= 0 && ticks == doneAt + plan.tail + 100) quit(mc, "scene recorded");
	}

	static void quit(Minecraft mc, String why) {
		if (quitting) return;
		quitting = true;
		SceneEngine.LOG.info("SceneEngine: finished ({})", why);
		if (watchMode) { mc.execute(() -> Inbox.onFinished(mc, why)); return; }
		mc.stop();
	}

	// =================================================================================================================
	// server thread
	// =================================================================================================================
	private static int sceneT = 0, settle = 0;
	private static float rateNow = 20f;   // the game speed the "slow" windows last set (ticks per real second)

	/** Sets the game speed for scene tick t from the plan's "slow" windows. Server and recording client both follow it,
	 *  and Flashback records one replay tick per client tick, so the replay (and the export) stays at normal speed. */
	private static void applyRate(MinecraftServer s, int t) {
		float r = plan.rateAt(t);
		if (r == rateNow) return;
		setRate(s, r);
		event("rate", t, Map.of("rate", r));
	}

	/** Changes the game speed now. The server already booked its next tick at the old speed (it books before running
	 *  the tick), but the client switches the moment the change reaches it: without re-booking, going back to normal
	 *  speed records ~4 client ticks against one server tick, and everything moving stops for a moment. */
	private static void setRate(MinecraftServer s, float r) {
		long before = s.tickRateManager().nanosecondsPerTick();
		s.tickRateManager().setTickRate(r);
		long after = s.tickRateManager().nanosecondsPerTick();
		var clock = (dev.sceneengine.mixin.ServerTickClock) s;
		clock.sceneengine$setNextTick(clock.sceneengine$nextTick() - before + after);
		rateNow = r;
	}
	private static final int SETTLE = 20;

	/** Run a command at the stage origin (so ~ ~ ~ is the origin), as the server, quietly; failures go in the log. */
	static void cmd(MinecraftServer s, String c) {
		if (c.startsWith("!")) {   // a scene special (Specials.java)
			try {
				if (!Specials.run(s, Math.max(0, sceneT), c.substring(1))) problem("unknown special '" + c + "'");
			} catch (Exception e) {
				problem("special failed: '" + c + "': " + e);
			}
			return;
		}
		double[] o = origin;
		String in = dimId() == null ? "" : "in " + dimId() + " ";
		execute(s, o == null ? (in.isEmpty() ? c : "execute " + in + "run " + c)
			: String.format(Locale.ROOT, "execute %spositioned %.3f %.3f %.3f run %s", in, o[0], o[1], o[2], c), c);
	}

	/** A command typed by the main player: "~ ~ ~" is where they stand, "@s" is them. Allowed everything, no chat reply. */
	static void cmdAsPlayer(MinecraftServer s, String c) {
		ServerPlayer p = mainPlayer(s);
		if (p != null) execute(s, p.createCommandSourceStack().withPermission(net.minecraft.server.permissions.LevelBasedPermissionSet.OWNER).withSuppressedOutput(), c, c, false);
	}

	/** The player being filmed: the world's owner, however many others are in the player list. */
	static ServerPlayer mainPlayer(MinecraftServer s) {
		var all = s.getPlayerList().getPlayers();
		for (ServerPlayer p : all) if (s.isSingleplayerOwner(p.nameAndId())) return p;
		return all.isEmpty() ? null : all.get(0);
	}

	/** The plan's dimension as a command id ("minecraft:the_nether"), or null for the overworld. */
	static String dimId() {
		if (plan == null || plan.dimension.equals("overworld")) return null;
		return plan.dimension.equals("nether") ? "minecraft:the_nether" : "minecraft:the_end";
	}

	/** The level the scene is staged in (the overworld unless the plan's stage says "dimension"). */
	static ServerLevel level(MinecraftServer s) {
		if (plan == null || plan.dimension.equals("overworld")) return s.overworld();
		ServerLevel l = s.getLevel(plan.dimension.equals("nether") ? net.minecraft.world.level.Level.NETHER : net.minecraft.world.level.Level.END);
		return l != null ? l : s.overworld();
	}

	/** A command with absolute world coordinates (not moved to the stage origin). */
	static void cmdAbs(MinecraftServer s, String c) { execute(s, dimId() == null ? c : "execute in " + dimId() + " run " + c, c); }

	static String labelOf(Entity e) { return LABELS.get(e.getUUID()); }

	/** The entity a plan means by a cast id or a label, or null if the name is neither. Works on both threads: an entity
	 *  has the same UUID on the client. */
	static UUID uuidOf(String name) {
		for (Plan.CastMember c : plan.cast) if (c.id.equals(name)) return c.uuid;
		for (var en : LABELS.entrySet()) if (en.getValue().equals(name)) return en.getKey();
		return null;
	}

	private static void execute(MinecraftServer s, String full, String c) {
		execute(s, s.createCommandSourceStack().withSuppressedOutput(), full, c, false);
	}

	/** The engine's own clean-up, which often finds nothing to clean ("already set", "no items were found"). */
	private static void quiet(MinecraftServer s, String c) {
		execute(s, s.createCommandSourceStack().withSuppressedOutput(), dimId() == null ? c : "execute in " + dimId() + " run " + c, c, true);
	}

	/** Clearing what isn't there (kill, clear, fill with air) is how plans tidy up, not a mistake. Goes by the message's
	 *  key: its text is in the game's language. */
	private static boolean harmless(String c, Exception e) {
		if (!(e instanceof com.mojang.brigadier.exceptions.CommandSyntaxException x && x.getRawMessage() instanceof Component m
			&& m.getContents() instanceof net.minecraft.network.chat.contents.TranslatableContents tc)) return false;
		String k = tc.getKey();
		return k.equals("argument.entity.notfound.entity") && c.startsWith("kill ") || k.startsWith("clear.failed")
			|| k.startsWith("commands.effect.clear") || k.equals("commands.gamerule.not_set") || k.equals("commands.setblock.failed") || k.equals("commands.fill.failed") && c.matches("fill .* (minecraft:)?air( .*)?");
	}

	private static void execute(MinecraftServer s, net.minecraft.commands.CommandSourceStack src, String full, String c, boolean quiet) {
		try {
			var parsed = s.getCommands().getDispatcher().parse(full, src);
			if (parsed.getReader().canRead()) {
				var errs = parsed.getExceptions();
				throw new IllegalStateException("parse stops at char " + parsed.getReader().getCursor()
					+ (errs.isEmpty() ? "" : ": " + errs.values().iterator().next().getMessage()));
			}
			int r = s.getCommands().getDispatcher().execute(parsed);
			// 0 is worth a line in the game log but isn't a problem: "gamerule x false", "scoreboard ... set 0" and an "execute if"
			// that isn't true yet all return it
			if (r == 0 && !quiet && !c.startsWith("gamerule") && !c.startsWith("gamemode") && !c.startsWith("tick")) SceneEngine.LOG.warn("SceneEngine: command had no effect: {}", c);
		} catch (Exception e) {
			if (quiet) return;
			if (harmless(c, e)) SceneEngine.LOG.info("SceneEngine: nothing to do: '{}': {}", c, e.getMessage());
			else problem("command failed: '" + c + "': " + e.getMessage());
		}
	}

	/** Only what the plan summons (and, in a map, what lives there already) is in the scene. A new world gets this from
	 *  the create-world screen; a map comes with its own rules. */
	private static void noSpawns(MinecraftServer s) {
		for (String r : new String[]{"spawn_mobs", "spawn_monsters", "spawn_patrols", "spawn_phantoms", "spawn_wandering_traders", "spawn_wardens"})
			quiet(s, "gamerule " + r + " false");
	}

	private static void stage(MinecraftServer s, ServerPlayer sp) {
		ServerLevel lvl = level(s);
		boolean map = plan.stageType.equals("world");
		if (map && dimId() != null && !lvl.dimension().identifier().toString().equals(dimId())) throw new IllegalStateException("this map has no " + dimId());
		boolean nether = plan.dimension.equals("nether");
		int ax = 0, az = 0;
		if (plan.at != null) { ax = plan.at[0]; az = plan.at[1]; }
		else if (plan.stageType.equals("natural") && plan.dimension.equals("overworld")) {
			int[] spot = findPlains(lvl);
			ax = spot[0]; az = spot[1];
		}
		int near = map ? 8 : 5;   // a real map is filmed with its surroundings
		for (int cx = -near; cx <= near; cx++) for (int cz = -near; cz <= near; cz++) lvl.getChunk((ax >> 4) + cx, (az >> 4) + cz);
		// a map's mobs come off the disk a moment after their chunk: without this the kill below runs before they exist
		if (map && !plan.keepEntities) lvl.waitForEntities(new net.minecraft.world.level.ChunkPos(ax >> 4, az >> 4), near);
		// the Nether has a bedrock roof, so its "highest block" is the roof: search down from under it for a floor instead
		int ground = plan.atY != null ? floorBelow(lvl, ax, plan.atY, az)
			: nether ? floorBelow(lvl, ax, 120, az) : lvl.getHeight(Heightmap.Types.MOTION_BLOCKING_NO_LEAVES, ax, az);
		// the grass platform is for the overworld surface only: never in the Nether or the End, or under a given floor height
		if (plan.stageType.equals("natural") && plan.level != null && plan.dimension.equals("overworld") && plan.atY == null)
			ground = levelBox(lvl, ax, az, ground);
		double floor = map ? floorTop(lvl, ax, plan.atY != null ? plan.atY : ground, az) : ground;
		if (map && plan.atY == null && floor < ground - 3) floor = ground;   // water, or branches low over the ground: not the cave or sea floor below
		origin = null;   // engine defaults run unpositioned
		s.tickRateManager().setTickRate(20f);   // normal speed until a "slow" window (and after a run that stopped inside one)
		rateNow = 20f;
		if (map) noSpawns(s);
		for (String c : new String[]{"time set 1000", "gamerule advance_time false", "gamerule advance_weather false", "weather clear",
				"difficulty normal", "clear @a", "effect clear @a"})
			quiet(s, c);
		if (!plan.keepEntities) quiet(s, "kill @e[type=!player]");
		if (map) {   // the save's player comes with a past: a seat, levels, wounds
			sp.stopRiding();
			sp.setExperienceLevels(0); sp.setExperiencePoints(0);
			sp.setHealth(sp.getMaxHealth());
		}
		cmd(s, "gamemode " + plan.gamemode + " @a");
		if (plan.protect) {
			cmd(s, "effect give @a resistance infinite 4 true");
			cmd(s, "effect give @a saturation infinite 0 true");
		}
		double[] o = {ax + 0.5, floor, az + 0.5};
		origin = o;
		double px = o[0] + plan.playerPos[0], py = o[1] + plan.playerPos[1], pz = o[2] + plan.playerPos[2];
		float yaw = plan.playerYaw != null ? plan.playerYaw : 0f;
		if (plan.playerFace != null)
			yaw = (float) Math.toDegrees(Math.atan2(-(o[0] + plan.playerFace[0] - px), o[2] + plan.playerFace[2] - pz));
		sp.teleportTo(lvl, px, py, pz, Set.of(), yaw, plan.playerPitch, false);
		Cast.stage(s, lvl);
		for (String c : plan.setup) cmd(s, c);
		// hold every mob on its mark until t = 0 (players are never frozen by /tick freeze)
		if (plan.freeze) cmd(s, "tick freeze");
		SceneEngine.LOG.info("SceneEngine: staged at origin {} {} {} (ground y {}), player at {} {} {}", o[0], o[1], o[2], floor, px, py, pz);
	}

	/** Natural stage: raise the plan's box to one flat grass level (the highest ground in it, so it's a low platform,
	 *  never a trench), and clear trees and plants above it. Blocks are set without neighbour updates, so cut leaves
	 *  don't decay and drop saplings. Returns the new standing height. */
	private static int levelBox(ServerLevel lvl, int ax, int az, int ground) {
		int[] b = plan.level;
		int x1 = ax + Math.min(b[0], b[2]), x2 = ax + Math.max(b[0], b[2]), z1 = az + Math.min(b[1], b[3]), z2 = az + Math.max(b[1], b[3]);
		for (int cx = (x1 >> 4) - 1; cx <= (x2 >> 4) + 1; cx++) for (int cz = (z1 >> 4) - 1; cz <= (z2 >> 4) + 1; cz++) lvl.getChunk(cx, cz);
		java.util.function.BiFunction<Integer, Integer, Integer> top = (x, z) -> {
			var m = new net.minecraft.core.BlockPos.MutableBlockPos(x, ground + 24, z);
			for (int y = ground + 24; y > ground - 12; y--) {
				m.setY(y);
				var st = lvl.getBlockState(m);
				if (st.isAir() || st.canBeReplaced() || st.is(net.minecraft.tags.BlockTags.LEAVES) || st.is(net.minecraft.tags.BlockTags.LOGS)) continue;
				return y;
			}
			return ground - 1;
		};
		int target = Integer.MIN_VALUE;
		int[][] tops = new int[x2 - x1 + 1][z2 - z1 + 1];
		for (int x = x1; x <= x2; x++) for (int z = z1; z <= z2; z++) { tops[x - x1][z - z1] = top.apply(x, z); target = Math.max(target, tops[x - x1][z - z1]); }
		target = Math.min(target, ground + 2);   // an outlier (a boulder) is cut, not built up to
		var m = new net.minecraft.core.BlockPos.MutableBlockPos();
		var dirt = Blocks.DIRT.defaultBlockState(); var grass = Blocks.GRASS_BLOCK.defaultBlockState(); var air = Blocks.AIR.defaultBlockState();
		for (int x = x1; x <= x2; x++) for (int z = z1; z <= z2; z++) {
			for (int y = Math.min(tops[x - x1][z - z1], target) + 1; y < target; y++) lvl.setBlock(m.set(x, y, z), dirt, 2);
			lvl.setBlock(m.set(x, target, z), grass, 2);
			for (int y = target + 1; y <= target + 24; y++) {
				m.set(x, y, z);
				if (!lvl.getBlockState(m).isAir()) lvl.setBlock(m, air, 2);
			}
		}
		SceneEngine.LOG.info("SceneEngine: levelled {}x{} blocks at y {} (ground was {})", x2 - x1 + 1, z2 - z1 + 1, target + 1, ground);
		return target + 1;
	}

	/** A dry plains spot near the world centre whose action area (x -8..8, z -16..10 round it) is dead level, with no
	 *  water within 40 blocks. Reads the terrain generator, so nothing has to load. */
	/** The standing height at x, z: going down from y0, the first solid block with two blocks of air above it (lava
	 *  doesn't count as a floor). Used under the Nether's roof (from 120) and for "at": [x, y, z]. Falls back to y0. */
	private static int floorBelow(ServerLevel lvl, int x, int y0, int z) {
		var m = new net.minecraft.core.BlockPos.MutableBlockPos();
		for (int y = y0; y > lvl.getMinY() + 1; y--) {
			var below = lvl.getBlockState(m.set(x, y - 1, z));
			if (lvl.getBlockState(m.set(x, y, z)).isAir() && lvl.getBlockState(m.set(x, y + 1, z)).isAir()
					&& below.isSolid() && below.getFluidState().isEmpty()) return y;
		}
		return y0;
	}

	/** Standing height in a real map: the top of the first thing with a surface at or below y0 that has room for a player
	 *  above it. Maps are full of floors that aren't whole blocks (carpet, slabs, paths), so this goes by the block's
	 *  shape. A nearly full block (a path, farmland) counts as full, or "~ ~ ~" would be the floor block itself. */
	private static double floorTop(ServerLevel lvl, int x, int y0, int z) {
		var m = new net.minecraft.core.BlockPos.MutableBlockPos();
		for (int y = y0; y > lvl.getMinY(); y--) {
			var shape = lvl.getBlockState(m.set(x, y, z)).getCollisionShape(lvl, m);
			if (shape.isEmpty()) continue;
			boolean room = lvl.getBlockState(m.set(x, y + 1, z)).getCollisionShape(lvl, m).isEmpty()
				&& lvl.getBlockState(m.set(x, y + 2, z)).getCollisionShape(lvl, m).isEmpty();
			double top = shape.max(net.minecraft.core.Direction.Axis.Y);
			if (room) return y + (top > 0.8 && top < 1 ? 1 : top);
		}
		problem("stage: no floor found under " + x + " " + y0 + " " + z + ", standing at y " + y0);
		return y0;
	}

	private static int[] findPlains(ServerLevel lvl) {
		var gen = lvl.getChunkSource().getGenerator();
		var rs = lvl.getChunkSource().randomState();
		java.util.function.IntBinaryOperator top = (x, z) -> gen.getBaseHeight(x, z, Heightmap.Types.WORLD_SURFACE_WG, lvl, rs);
		java.util.function.IntBinaryOperator floor = (x, z) -> gen.getBaseHeight(x, z, Heightmap.Types.OCEAN_FLOOR_WG, lvl, rs);
		java.util.function.BiPredicate<Integer, Integer> plains = (x, z) -> {
			var b = lvl.getUncachedNoiseBiome(x >> 2, 64 >> 2, z >> 2);
			return b.is(net.minecraft.world.level.biome.Biomes.PLAINS) || b.is(net.minecraft.world.level.biome.Biomes.SUNFLOWER_PLAINS);
		};
		int step = 48;
		for (int ring = 0; ring <= 60; ring++) {
			for (int i = -ring; i <= ring; i++) for (int j = -ring; j <= ring; j++) {
				if (Math.max(Math.abs(i), Math.abs(j)) != ring) continue;
				int cx = i * step, cz = j * step;
				if (!plains.test(cx, cz)) continue;
				int y0 = top.applyAsInt(cx, cz);
				if (y0 <= lvl.getSeaLevel() + 1) continue;
				boolean ok = true;
				for (int dx = -14; dx <= 14 && ok; dx += 4) for (int dz = -24; dz <= 14 && ok; dz += 4)
					ok = Math.abs(top.applyAsInt(cx + dx, cz + dz) - y0) <= 1;
				for (int dx = -32; dx <= 32 && ok; dx += 16) for (int dz = -32; dz <= 32 && ok; dz += 16) {
					int y = top.applyAsInt(cx + dx, cz + dz);
					ok = y >= floor.applyAsInt(cx + dx, cz + dz) && y > lvl.getSeaLevel() + 1;
				}
				if (ok) {
					SceneEngine.LOG.info("SceneEngine: plains spot at {} {} (ground {})", cx, cz, y0);
					return new int[]{cx, cz};
				}
			}
		}
		SceneEngine.LOG.warn("SceneEngine: no level plains spot found, staging at 0 0");
		return new int[]{0, 0};
	}

	// ---- the log ---------------------------------------------------------------------------------------------------
	private static final JsonArray PLAYER_ROWS = new JsonArray();
	private static final Map<UUID, String> LABELS = new ConcurrentHashMap<>();
	private static final Map<String, JsonObject> ENTITY_LOGS = new LinkedHashMap<>();
	private static final Map<UUID, Integer> LAST_DIR = new HashMap<>();
	private static final java.util.Set<UUID> GONE = new java.util.HashSet<>();
	private static final Map<String, Integer> TYPE_COUNT = new HashMap<>();
	private static final Map<UUID, Float> LAST_HP = new HashMap<>();

	static double r3(double v) { return Math.round(v * 1000.0) / 1000.0; }

	static void serverTick(MinecraftServer s) {
		if (plan == null || !"record".equals(mode) || !sceneRequested || sceneDone || origin == null) return;
		// settle: unfreeze, then give the server a second before t = 0 (the first ticks after the start often lag and
		// then catch up in a burst, which shows as fast/slow motion in the replay)
		if (settle < SETTLE) {
			if (settle == 0) Specials.keepWardensUp(s);
			if (settle == 0 && plan.freeze) cmd(s, "tick unfreeze");
			settle++;
			return;
		}
		int t = sceneT;
		if (t == 0) event("start", 0, null);
		applyRate(s, t);
		runEvents(s, t);
		Props.tick(s, t);
		Specials.tick(s, t);
		Cast.tick(s, t);
		ServerPlayer sp = mainPlayer(s);
		if (sp != null) {
			JsonArray row = new JsonArray();
			row.add(t); row.add(recTick);
			row.add(r3(sp.getX())); row.add(r3(sp.getY())); row.add(r3(sp.getZ()));
			row.add(r3(sp.getYRot())); row.add(r3(sp.getXRot())); row.add(sp.onGround() ? 1 : 0);
			// XP and what the hand holds: proof for anything about levels or durability
			row.add(sp.experienceLevel); row.add(sp.totalExperience); row.add(r3(sp.experienceProgress));
			row.add(sp.getInventory().getSelectedSlot()); row.add(sp.getMainHandItem().getDamageValue());
			row.add(r3(sp.getHealth())); row.add(sp.isSleeping() ? 1 : 0);
			synchronized (PLAYER_ROWS) { PLAYER_ROWS.add(row); }
			watch(level(s), sp, t);
		}
		serverT = t;
		sceneT++;
		if (t >= plan.length) {
			if (rateNow != 20f) { setRate(s, 20f); event("rate", t, Map.of("rate", 20f)); }
			Specials.finish();
			Cast.finish();
			event("end", t, null); sceneDone = true;
		}
	}

	private static void runEvents(MinecraftServer s, int t) {
		for (Plan.Event ev : plan.events) {
			if (ev.finished) continue;
			if (ev.nextRun < 0) {
				int due = ev.due();
				if (due < 0 || due > t) continue;
				ev.nextRun = due;
			}
			if (ev.nextRun > t) continue;
			for (String c : ev.cmds) cmd(s, c);
			if (ev.id != null) event(ev.id, t, null);
			int until = ev.until >= 0 ? ev.until : plan.length;
			if (ev.every > 0 && t + ev.every <= until) ev.nextRun = t + ev.every;
			else ev.finished = true;
		}
	}

	/** Logs every watched entity's position each tick (plus creeper fuse state), and names the moments that matter. */
	private static void watch(ServerLevel lvl, ServerPlayer sp, int t) {
		Set<UUID> seen = new java.util.HashSet<>();
		if (!plan.watch.isEmpty()) for (Entity e : lvl.getAllEntities()) {
			String type = BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString();
			if (!plan.watch.contains(type) || !e.isAlive() || e instanceof Cast.Member) continue;
			String label = labelOf(e);
			if (label == null) {
				String shortType = type.substring(type.indexOf(':') + 1);
				label = shortType + "#" + TYPE_COUNT.merge(shortType, 1, Integer::sum);
				track(e, label, t);
			}
			seen.add(e.getUUID());
			logRow(e, label, sp, t);
		}
		Cast.log(sp, t, seen);
		for (var en : LABELS.entrySet()) {
			if (!seen.contains(en.getKey()) && !GONE.contains(en.getKey())) {
				JsonArray rows = ENTITY_LOGS.get(en.getValue()).getAsJsonArray("rows");
				if (rows.isEmpty()) continue;
				JsonArray lastRow = rows.get(rows.size() - 1).getAsJsonArray();
				if (lastRow.get(0).getAsInt() == t - 1) {
					event(en.getValue() + ".gone", t, null);   // exploded, died or despawned
					GONE.add(en.getKey());
				}
			}
		}
	}

	/** Starts logging an entity under a label ("zombie#1", or a cast member's id). From then on logRow() adds its rows, and
	 *  its .hurt and .death events are logged by themselves. */
	static void track(Entity e, String label, int t) {
		LABELS.put(e.getUUID(), label);
		JsonObject lg = new JsonObject();
		lg.addProperty("type", shortType(e));
		lg.add("size", size(e));
		JsonArray cols = new JsonArray();
		for (String c : e instanceof Creeper ? new String[]{"t", "rec", "x", "y", "z", "dist", "swell", "swellDir", "hp"} : new String[]{"t", "rec", "x", "y", "z", "dist", "hp"}) cols.add(c);
		lg.add("columns", cols);
		lg.add("rows", new JsonArray());
		synchronized (ENTITY_LOGS) { ENTITY_LOGS.put(label, lg); }
		event(label + ".appear", t, Map.of("x", r3(e.getX()), "y", r3(e.getY()), "z", r3(e.getZ())));
	}

	/** One tick of a tracked entity. "hp" is always the last column (null for things without health). */
	static void logRow(Entity e, String label, ServerPlayer sp, int t) {
		double dist = Math.sqrt(e.distanceToSqr(sp));
		JsonArray row = new JsonArray();
		row.add(t); row.add(recTick); row.add(r3(e.getX())); row.add(r3(e.getY())); row.add(r3(e.getZ())); row.add(r3(dist));
		if (e instanceof Creeper c) {
			row.add(r3(c.getSwelling(1f)));
			int dir = c.getSwellDir();
			row.add(dir);
			Integer last = LAST_DIR.put(e.getUUID(), dir);
			if (last != null && last <= 0 && dir > 0) {
				event(label + ".swell_start", t, Map.of("dist", r3(dist)));
				FIRST.putIfAbsent("creeper.swell_start", t);
			}
			if (last != null && last > 0 && dir <= 0) {
				event(label + ".swell_stop", t, Map.of("dist", r3(dist), "swell", r3(c.getSwelling(1f))));
				FIRST.putIfAbsent("creeper.swell_stop", t);
			}
		}
		if (e instanceof LivingEntity le) { row.add(r3(le.getHealth())); LAST_HP.put(e.getUUID(), le.getHealth()); }
		else row.add(com.google.gson.JsonNull.INSTANCE);
		synchronized (ENTITY_LOGS) {
			JsonObject lg = ENTITY_LOGS.get(label);
			lg.getAsJsonArray("rows").add(row);
			JsonArray was = lg.getAsJsonArray("size"), now = size(e);   // it can grow (a slime, a scale attribute): keep the largest
			if (now.get(1).getAsDouble() > was.get(1).getAsDouble()) lg.add("size", now);
		}
	}

	static String shortType(Entity e) { return BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).getPath(); }

	/** [width, height] of the real bounding box in blocks, scale included. */
	private static JsonArray size(Entity e) {
		JsonArray a = new JsonArray();
		a.add(r3(e.getBoundingBox().getXsize())); a.add(r3(e.getBoundingBox().getYsize()));
		return a;
	}

	private static boolean sceneRunning() {
		return plan != null && "record".equals(mode) && sceneRequested && !sceneDone && settle >= SETTLE && origin != null;
	}

	/** Who did it: a label, "player" for the filmed player, a type for anything unwatched, else the damage's own name ("fall"). */
	private static String by(DamageSource src) {
		Entity a = src.getEntity();
		if (a == null) return src.getMsgId();
		String l = labelOf(a);
		return l != null ? l : shortType(a);
	}

	/** The name an entity's events are logged under: its label, "player" for the filmed player, null if nobody asked. */
	private static String nameOf(LivingEntity e) {
		String l = labelOf(e);
		return l != null ? l : e instanceof ServerPlayer p && p == mainPlayer(p.level().getServer()) ? "player" : null;
	}

	/** Fabric calls this for every hit that hurts but doesn't kill. */
	static void onHurt(LivingEntity e, DamageSource src, float amount) {
		if (!sceneRunning() || amount <= 0 || e.level().isClientSide()) return;
		String n = nameOf(e);
		if (n == null) return;
		named(e, n, ".hurt", Map.of("amount", r3(amount), "by", by(src)));
		LAST_HP.put(e.getUUID(), e.getHealth());
	}

	/** The hit that kills: Fabric reports only the death, so the last hurt (all the health that was left) is logged here too. */
	static void onDeath(LivingEntity e, DamageSource src) {
		if (!sceneRunning() || e.level().isClientSide()) return;
		String n = nameOf(e);
		if (n == null) return;
		Float hp = LAST_HP.get(e.getUUID());
		if (hp != null && hp > 0) named(e, n, ".hurt", Map.of("amount", r3(hp), "by", by(src)));
		named(e, n, ".death", Map.of("by", by(src)));
	}

	/** Logs "zombie#1.hurt", and lets "zombie.hurt" trigger things too: the first zombie it happens to. */
	private static void named(LivingEntity e, String name, String what, Map<String, Object> extra) {
		event(name + what, sceneT, extra);
		if (name.contains("#")) FIRST.putIfAbsent(name.substring(0, name.indexOf('#')) + what, sceneT);
	}

	/** Everything in the plan that waited for a moment that never came. */
	private static void neverFired() {
		for (Plan.Event ev : plan.events) if (ev.nextRun < 0) never("event '" + (ev.id != null ? ev.id : ev.cmds.get(0)) + "'", ev);
		for (Plan.Action a : plan.actions) if (!a.started) never("action '" + (a.id != null ? a.id : a.kind) + "'" + (a.who != null ? " of " + a.who : ""), a);
		for (Props.Prop p : Props.PROPS) {
			if (p.inAt < 0) never("prop '" + p.id + "'", p.in);
			else if (p.out != null && p.outAt < 0 && p.out.due() < 0) never("prop '" + p.id + "' (out)", p.out);
		}
	}

	private static void never(String what, Plan.When w) {
		int due = w.due();
		problem(what + " never happened: " + (due < 0 ? "its trigger '" + w.after + "' never fired"
			: due <= plan.length ? "it was due at t = " + due : "it was due at t = " + due + ", after the scene's end (" + plan.length + ")"));
	}

	/** Write log.json: player rows, watched entities, events, and the numbers needed to line the replay up. */
	static void writeLog() {
		try {
			Files.createDirectories(out);
			JsonObject root = new JsonObject();
			root.addProperty("plan", plan.name);
			JsonArray o = new JsonArray();
			for (double v : origin) o.add(v);
			root.add("origin", o);
			root.addProperty("lead", plan.lead);
			root.addProperty("length", plan.length);
			root.addProperty("recorded", flashback);
			root.addProperty("note", "t = scene tick (server); rec = Flashback replay tick at that moment (client, +-1). Positions are world coordinates.");
			JsonObject player = new JsonObject();
			JsonArray cols = new JsonArray();
			for (String c : new String[]{"t", "rec", "x", "y", "z", "yaw", "pitch", "onGround", "xpLevel", "xpTotal", "xpProgress", "slot", "handDamage", "health", "sleeping"}) cols.add(c);
			player.add("columns", cols);
			synchronized (PLAYER_ROWS) { player.add("rows", PLAYER_ROWS.deepCopy()); }
			root.add("player", player);
			JsonObject ents = new JsonObject();
			synchronized (ENTITY_LOGS) { ENTITY_LOGS.forEach((k, v) -> ents.add(k, v.deepCopy())); }
			root.add("entities", ents);
			JsonArray evs = new JsonArray();
			synchronized (EVENT_LOG) { for (JsonObject e : EVENT_LOG) evs.add(e); }
			root.add("events", evs);
			neverFired();
			JsonArray probs = new JsonArray();
			synchronized (PROBLEMS) { PROBLEMS.forEach((k, at) -> probs.add((at < 0 ? "staging" : "t = " + at) + ": " + k)); }
			root.add("problems", probs);
			Files.writeString(out.resolve("log.json"), new GsonBuilder().create().toJson(root));
			SceneEngine.LOG.info("SceneEngine: log written to {}", out.resolve("log.json"));
		} catch (Exception e) {
			SceneEngine.LOG.error("SceneEngine: log failed", e);
		}
	}

	static JsonObject readLog() throws Exception {
		return JsonParser.parseString(Files.readString(out.resolve("log.json"))).getAsJsonObject();
	}
}
