package dev.sceneengine.mixin;

import com.mojang.authlib.GameProfile;
import dev.sceneengine.SkinBook;
import net.minecraft.client.multiplayer.PlayerInfo;
import net.minecraft.world.entity.player.PlayerSkin;
import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Cast members wear the skin the looks pack has for their name, while filming and in the export. */
@Mixin(PlayerInfo.class)
public abstract class CastSkins {
	@Shadow @Final private GameProfile profile;

	@Inject(method = "getSkin", at = @At("HEAD"), cancellable = true)
	private void sceneengine$castSkin(CallbackInfoReturnable<PlayerSkin> cir) {
		PlayerSkin s = SkinBook.of(profile.name());
		if (s != null) cir.setReturnValue(s);
	}
}
