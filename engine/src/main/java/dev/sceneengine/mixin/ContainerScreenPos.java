package dev.sceneengine.mixin;

import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

/** Where an open menu is drawn on the screen: a slot's place is relative to this corner (see Menus). */
@Mixin(AbstractContainerScreen.class)
public interface ContainerScreenPos {
	@Accessor("leftPos") int sceneengine$left();
	@Accessor("topPos") int sceneengine$top();
}
