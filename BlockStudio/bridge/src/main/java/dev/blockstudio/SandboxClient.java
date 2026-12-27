package dev.blockstudio;

import net.minecraft.client.Minecraft;
import net.minecraft.client.Screenshot;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.core.registries.Registries;
import net.minecraft.world.Difficulty;
import net.minecraft.world.level.GameRules;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.LevelSettings;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.RenderFrameEvent;
import net.neoforged.neoforge.common.NeoForge;
import org.lwjgl.glfw.GLFW;

/** Only linked on the physical client, and only when the opt-in session property is present. */
final class SandboxClient {
    private static boolean booted;
    private static boolean hidden;

    static void register() {
        NeoForge.EVENT_BUS.addListener(SandboxClient::client);
        NeoForge.EVENT_BUS.addListener(SandboxClient::render);
    }

    private static void client(ClientTickEvent.Post event) {
        if (!Boolean.getBoolean("blockstudio.boot")) return;
        var mc=Minecraft.getInstance();
        if (SandboxSession.finished()) {
            mc.stop();
            return;
        }
        mc.options.pauseOnLostFocus=false;
        if (Boolean.getBoolean("blockstudio.hidden")&&!hidden) {
            GLFW.glfwHideWindow(mc.getWindow().getWindow());
            hidden=true;
        }
        mc.options.hideGui=Boolean.getBoolean("blockstudio.hidden");
        if (booted || !(mc.screen instanceof TitleScreen) || mc.getOverlay()!=null) return;
        booted=true;
        var rules=new GameRules();
        rules.getRule(GameRules.RULE_DOMOBSPAWNING).set(false,null);
        rules.getRule(GameRules.RULE_DAYLIGHT).set(false,null);
        rules.getRule(GameRules.RULE_WEATHER_CYCLE).set(false,null);
        rules.getRule(GameRules.RULE_RANDOMTICKING).set(0,null);
        var info=new LevelSettings(SandboxSession.LEVEL,GameType.SPECTATOR,false,Difficulty.PEACEFUL,
                true,rules,WorldDataConfiguration.DEFAULT);
        mc.createWorldOpenFlows().createFreshLevel(SandboxSession.LEVEL,info,
                new WorldOptions(771L,false,false),
                registry -> registry.registryOrThrow(Registries.WORLD_PRESET).getHolderOrThrow(WorldPresets.FLAT)
                        .value().createWorldDimensions(),mc.screen);
    }

    private static void render(RenderFrameEvent.Post event) {
        var request=SandboxSession.screenshot;
        if (request==null) return;
        var mc=Minecraft.getInstance();
        if (mc.getSingleplayerServer()==null || mc.getSingleplayerServer().isPublished() || mc.player==null ||
                mc.screen!=null || mc.getOverlay()!=null) return;
        try (var image=Screenshot.takeScreenshot(mc.getMainRenderTarget())) {
            image.writeToFile(SandboxSession.DIR.resolve(request+".png"));
        } catch (Exception ex) {
            SandboxSession.captureError=ex.toString();
        } finally {
            SandboxSession.screenshot=null;
        }
    }
}
