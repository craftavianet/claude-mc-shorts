package dev.sceneengine.mixin;

import net.minecraft.client.MouseHandler;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** The mouse position the game (and Flashback's recorder) reads. The real mouse is locked out while filming
 *  (InputLockMouse), so the scripted hovers in Menus are the only thing that moves it. */
@Mixin(MouseHandler.class)
public interface MouseSpot {
	@Accessor("xpos") void sceneengine$setX(double x);
	@Accessor("ypos") void sceneengine$setY(double y);
}
