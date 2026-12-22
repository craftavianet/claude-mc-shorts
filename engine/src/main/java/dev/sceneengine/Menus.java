package dev.sceneengine;

import com.google.gson.JsonObject;
import dev.sceneengine.mixin.ContainerScreenPos;
import dev.sceneengine.mixin.MouseSpot;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.client.gui.screens.inventory.CreativeModeInventoryScreen;
import net.minecraft.client.gui.screens.inventory.InventoryScreen;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.inventory.ContainerInput;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.Vec3;

import java.util.ArrayDeque;
import java.util.Map;

/**
 * The main player's menu actions, for a "pov" camera: open a chest (or any block with a menu), open the inventory, move
 * the mouse to a slot, click it, close. Flashback records the open menu and the mouse once per client tick and draws
 * both again in a pov export, so the mouse here glides to a slot over several ticks instead of jumping.
 *
 * Orders run one after another, at most one step per tick: a click planned while the mouse is still on its way waits
 * for it, like a hand would. Everything runs on the client thread, from Actor.
 */
final class Menus {
	private static final class Order {
		String kind, id;
		BlockPos at;            // open
		int slot, button, glide;
		boolean shift;
		int ticks = 0, clicked = -1, setOff = -1;
		boolean arrived = false;
		double x0, y0;          // where the mouse was when it set off (gui pixels)
	}

	private static final int MENU_WAIT = 20;   // ticks a menu gets to appear after the click (it comes from the server)

	private static final ArrayDeque<Order> QUEUE = new ArrayDeque<>();
	private static int held = -1;              // the slot the mouse rests on
	private static double mx, my;              // the scripted mouse, in gui pixels
	private static boolean wasOpen = false;

	static void reset() { QUEUE.clear(); held = -1; mx = my = 0; wasOpen = false; }

	static boolean handles(String kind) {
		return switch (kind) { case "open", "inventory", "hover", "click", "close", "command" -> true; default -> false; };
	}

	/** true while any menu is on screen: the head holds still then, as a real player's does. */
	static boolean open(Minecraft mc) { return mc.gui.screen() != null; }

	/** An action from the plan starts: "command" runs now, the others join the queue and are logged when they happen. */
	static void start(Minecraft mc, Plan.Action a, String id) {
		JsonObject o = a.args;
		if (a.kind.equals("command")) {
			if (!o.has("cmd")) { Director.problem("action '" + id + "': command needs \"cmd\""); return; }
			String c = o.get("cmd").getAsString().replaceFirst("^/", "");
			var server = mc.getSingleplayerServer();
			server.execute(() -> Director.cmdAsPlayer(server, c));
			Actor.log(mc, id, Map.of("action", "command"));
			return;
		}
		Order q = new Order();
		q.kind = a.kind; q.id = id;
		if (a.kind.equals("open")) {
			if (!o.has("at")) { Director.problem("action '" + id + "': open needs \"at\": [x, y, z]"); return; }
			double[] w = Actor.world(Plan.vec(o.get("at")));
			q.at = BlockPos.containing(w[0], w[1], w[2]);
		}
		if (a.kind.equals("hover") || a.kind.equals("click")) {
			if (!o.has("slot")) { Director.problem("action '" + id + "': " + a.kind + " needs \"slot\""); return; }
			q.slot = o.get("slot").getAsInt();
			q.button = o.has("button") ? o.get("button").getAsInt() : 0;
			q.shift = o.has("shift") && o.get("shift").getAsBoolean();
			q.glide = o.has("ticks") ? o.get("ticks").getAsInt() : 0;
		}
		QUEUE.add(q);
	}

	/** Every client tick while the scene is on stage. */
	static void tick(Minecraft mc) {
		var menu = mc.gui.screen() instanceof AbstractContainerScreen<?> m ? m : null;
		if (menu == null) held = -1;
		else if (!wasOpen) centre(mc);   // the game puts the mouse in the middle when a menu opens
		wasOpen = menu != null;
		Order q = QUEUE.peek();
		if (q != null && step(mc, q, menu)) QUEUE.poll();
		if (menu != null && held >= 0 && held < menu.getMenu().slots.size()) {   // stay on the slot if the menu moves
			double[] p = slotAt(menu, held);
			put(mc, p[0], p[1]);
		}
	}

	/** One tick of an order; true when it's done (or has failed). */
	private static boolean step(Minecraft mc, Order q, AbstractContainerScreen<?> menu) {
		q.ticks++;
		var p = mc.player;
		switch (q.kind) {
			case "open" -> {
				Vec3 c = Vec3.atCenterOf(q.at);
				if (q.clicked < 0) {
					if (q.ticks == 1) {
						if (menu != null) p.closeContainer();
						Actor.lookAt(c.x, c.y, c.z, 10);
					}
					if (Actor.offTarget() > 8 && q.ticks < 15) return false;   // turn to the block first
					centre(mc);
					mc.gameMode.useItemOn(p, InteractionHand.MAIN_HAND, new BlockHitResult(c, Direction.UP, q.at, false));
					p.swing(InteractionHand.MAIN_HAND, p.getMainHandItem().getAttackAnimation(), true);
					q.clicked = q.ticks;
					Actor.log(mc, q.id, Map.of("action", "open"));
					return false;
				}
				if (mc.gui.screen() != null) return true;
				if (q.ticks - q.clicked < MENU_WAIT) return false;
				double d = p.getEyePosition().distanceTo(c);
				Director.problem("open '" + q.id + "': no menu came up for the "
					+ net.minecraft.core.registries.BuiltInRegistries.BLOCK.getKey(mc.level.getBlockState(q.at).getBlock()).getPath()
					+ " (" + Director.r3(d) + " blocks from the player's eyes" + (d > 4.5 ? ", out of reach" : p.isShiftKeyDown() ? ", and the player is sneaking" : "") + ")");
				return true;
			}
			case "inventory" -> {
				centre(mc);
				if (mc.gameMode.isServerControlledInventory()) p.sendOpenInventory();   // riding a horse, a llama ...
				else mc.gui.setScreen(new InventoryScreen(p));
				Actor.log(mc, q.id, Map.of("action", "inventory"));
				return true;
			}
			case "close" -> {
				Screen sc = mc.gui.screen();
				if (sc == null) { Director.problem("close '" + q.id + "': no menu is open"); return true; }
				if (menu != null) p.closeContainer(); else mc.gui.setScreen(null);
				Actor.log(mc, q.id, Map.of("action", "close"));
				return true;
			}
			default -> {   // hover, click
				if (menu == null) {
					if (q.ticks < MENU_WAIT) return false;   // it may still be opening
					Director.problem(q.kind + " '" + q.id + "' on slot " + q.slot + ": no menu is open");
					return true;
				}
				var slots = menu.getMenu().slots;
				if (menu instanceof CreativeModeInventoryScreen || q.slot < 0 || q.slot >= slots.size()) {
					Director.problem(q.kind + " '" + q.id + "': " + (menu instanceof CreativeModeInventoryScreen
						? "the creative inventory can't be filmed, use survival" : "slot " + q.slot + " doesn't exist, this menu has slots 0-" + (slots.size() - 1)));
					return true;
				}
				if (!q.arrived) {
					boolean there = held == q.slot;   // a hover brought it here already
					if (!there && !glide(mc, menu, q)) return false;
					q.arrived = true;
					if (q.kind.equals("hover")) { Actor.log(mc, q.id, Map.of("action", "hover", "slot", q.slot)); return true; }
					if (!there) return false;   // arrive first, press on the next tick
				}
				if (!slots.get(q.slot).hasItem() && menu.getMenu().getCarried().isEmpty())
					Director.problem("click '" + q.id + "': slot " + q.slot + " is empty and the mouse holds nothing");
				mc.gameMode.handleContainerInput(menu.getMenu().containerId, q.slot, q.button, q.shift ? ContainerInput.QUICK_MOVE : ContainerInput.PICKUP, p);
				Actor.log(mc, q.id, Map.of("action", "click", "slot", q.slot));
				return true;
			}
		}
	}

	/** Moves the mouse towards the slot, easing in and out; true once it's there. Far slots take a little longer. */
	private static boolean glide(Minecraft mc, AbstractContainerScreen<?> menu, Order q) {
		double[] to = slotAt(menu, q.slot);
		if (q.setOff < 0) {
			q.setOff = q.ticks - 1; q.x0 = mx; q.y0 = my; held = -1;
			if (q.glide <= 0) q.glide = (int) Math.max(4, Math.min(10, 3 + Math.hypot(to[0] - mx, to[1] - my) / 20));
		}
		double u = Math.min(1, (q.ticks - q.setOff) / (double) q.glide), e = u * u * (3 - 2 * u);
		put(mc, q.x0 + (to[0] - q.x0) * e, q.y0 + (to[1] - q.y0) * e);
		if (u < 1) return false;
		held = q.slot;
		return true;
	}

	/** The middle of a slot in gui pixels, wherever the menu is drawn right now. */
	private static double[] slotAt(AbstractContainerScreen<?> menu, int slot) {
		var s = menu.getMenu().slots.get(slot);
		var at = (ContainerScreenPos) menu;
		return new double[]{at.sceneengine$left() + s.x + 8, at.sceneengine$top() + s.y + 8};
	}

	private static void centre(Minecraft mc) {
		put(mc, mc.getWindow().getGuiScaledWidth() / 2.0, mc.getWindow().getGuiScaledHeight() / 2.0);
	}

	private static void put(Minecraft mc, double x, double y) {
		mx = x; my = y;
		var w = mc.getWindow();
		var mouse = (MouseSpot) mc.mouseHandler;   // the game keeps the mouse in window pixels
		mouse.sceneengine$setX(x * w.getScreenWidth() / w.getGuiScaledWidth());
		mouse.sceneengine$setY(y * w.getScreenHeight() / w.getGuiScaledHeight());
	}

	/** The scene is over: name what never got done. */
	static void finish() {
		for (Order q : QUEUE) Director.problem(q.kind + " '" + q.id + "' wasn't finished when the scene ended");
		QUEUE.clear();
	}
}
