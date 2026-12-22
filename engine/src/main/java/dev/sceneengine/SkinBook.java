package dev.sceneengine;

import com.google.gson.JsonParser;
import net.minecraft.client.Minecraft;
import net.minecraft.core.ClientAsset;
import net.minecraft.resources.Identifier;
import net.minecraft.world.entity.player.PlayerModelType;
import net.minecraft.world.entity.player.PlayerSkin;

import java.util.HashMap;
import java.util.Map;

/**
 * Skins of the cast, by player name. The looks pack (tools/scene.py) lists them in assets/sceneengine/cast.json:
 * {"Kor": {"texture": "sceneengine:entity/cast/kor", "slim": false}}. Going by name makes them work in a replay too, where
 * a player is nothing but their recorded name and UUID.
 */
public final class SkinBook {
	private static final Identifier LIST = Identifier.fromNamespaceAndPath("sceneengine", "cast.json");
	private static volatile Map<String, PlayerSkin> skins;

	/** The next question reads the list again (another plan, or a reloaded pack). */
	static void reset() { skins = null; }

	/** This player's own skin, or null: the game's default. */
	public static PlayerSkin of(String name) {
		Map<String, PlayerSkin> m = skins;
		if (m == null) skins = m = read();
		return m.get(name);
	}

	private static Map<String, PlayerSkin> read() {
		Map<String, PlayerSkin> m = new HashMap<>();
		var res = Minecraft.getInstance().getResourceManager();
		var list = res.getResource(LIST);
		if (list.isEmpty()) return m;
		try (var in = list.get().openAsReader()) {
			for (var e : JsonParser.parseReader(in).getAsJsonObject().entrySet()) {
				var o = e.getValue().getAsJsonObject();
				var tex = new ClientAsset.ResourceTexture(Identifier.parse(o.get("texture").getAsString()));
				if (res.getResource(tex.texturePath()).isEmpty()) {
					SceneEngine.LOG.warn("SceneEngine: the skin of '{}' is missing from the looks pack: {}", e.getKey(), tex.texturePath());
					continue;
				}
				m.put(e.getKey(), new PlayerSkin(tex, null, null, o.has("slim") && o.get("slim").getAsBoolean() ? PlayerModelType.SLIM : PlayerModelType.WIDE, true));
			}
			SceneEngine.LOG.info("SceneEngine: skins for {}", m.keySet());
		} catch (Exception e) {
			SceneEngine.LOG.warn("SceneEngine: could not read {}: {}", LIST, e.toString());
		}
		return m;
	}
}
