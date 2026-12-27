package dev.gamebridge;

import com.google.gson.JsonObject;
import com.mojang.authlib.GameProfile;
import io.netty.channel.embedded.EmbeddedChannel;
import java.util.*;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.network.Connection;
import net.minecraft.network.protocol.PacketFlow;
import net.minecraft.server.level.*;
import net.minecraft.server.network.CommonListenerCookie;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.*;
import net.minecraft.world.item.*;
import net.minecraft.world.level.GameType;
import net.minecraft.world.phys.Vec3;
import net.neoforged.neoforge.network.connection.ConnectionType;
import net.neoforged.neoforge.network.registration.NetworkRegistry;
import static dev.gamebridge.Jsons.*;

/**
 * Embedded server players, with no network client. Run player inventory/health ticks on game time.
 * Kinematic controls use collision resolution, never a fabricated hurt result.
 */
final class Players {
    private static final class Bot extends ServerPlayer {
        final EmbeddedChannel channel;
        String movement="stand";
        Vec3 velocity=Vec3.ZERO;
        int remaining;
        Entity target;
        double speed;
        double distance;
        Bot(ServerLevel w,GameProfile profile,ClientInformation info,EmbeddedChannel channel) {
            super(w.getServer(),w,profile,info);
            this.channel=channel;
        }
        @Override public void tick() {
            if (level().tickRateManager().runsNormally()) super.tick();
            else tickCount--;
            // Vanilla exempts players from tick freeze. Keep our synthetic player's immunity timers paused.
            if (channel!=null) {channel.runPendingTasks();channel.releaseOutbound();}
        }
    }
    private final Lab lab;
    private final List<Bot> bots=new ArrayList<>();
    Players(Lab lab) {this.lab=lab;}

    ServerPlayer create(String id,JsonObject a) {
        check(id.matches("[a-zA-Z0-9_]{1,16}") && !id.equalsIgnoreCase("BridgeLab"),"Invalid test player name");
        check(bots.size()<8,"At most eight scripted players");
        var location=pos(a,"pos");
        var w=lab.level;
        var login=new GameProfile(UUID.randomUUID(),id);
        var client=ClientInformation.createDefault();
        var conn=new Connection(PacketFlow.SERVERBOUND);
        var channel=new EmbeddedChannel(conn);
        NetworkRegistry.configureMockConnection(conn);
        var p=new Bot(w,login,client,channel);
        var cookie=new CommonListenerCookie(login,0,client,false,ConnectionType.NEOFORGE);
        try {
            w.getServer().getPlayerList().placeNewPlayer(conn,p,cookie);
            bots.add(p);
            if (p.serverLevel()!=w) p.teleportTo(w,location.x,location.y,location.z,0,0);
            check(p.serverLevel()==w,"Test player could not enter observer dimension");
            p.setGameMode(GameType.SURVIVAL);
            p.hasChangedDimension();
            p.getInventory().clearContent();
            p.removeAllEffects();
            p.setHealth(p.getMaxHealth());
            lab.move(p,location,a);
            w.getChunkSource().move(p);
            return p;
        } catch(RuntimeException e) {
            if (w.getServer().getPlayerList().getPlayer(p.getUUID())!=null) remove(p);
            else channel.finishAndReleaseAll();
            throw e;
        }
    }
    void remove(ServerPlayer p) {
        check(p instanceof Bot,"Only test players can be removed");
        var bot=(Bot)p;
        if (bots.remove(bot)) {
            lab.level.getServer().getPlayerList().remove(p);
            bot.channel.finishAndReleaseAll();
        }
    }
    void clear() {for (var b:List.copyOf(bots)) remove(b);}
    private static void aim(Bot b,Entity target) {
        var offset=target.getBoundingBox().getCenter().subtract(b.getEyePosition());
        b.setYRot((float)Math.toDegrees(Math.atan2(-offset.x,offset.z)));
        b.setXRot((float)-Math.toDegrees(Math.atan2(offset.y,offset.horizontalDistance())));
        b.setYHeadRot(b.getYRot());
        b.setYBodyRot(b.getYRot());
    }
    private void ranged(Bot b,boolean canFire) {
        if (!canFire || !(b.getMainHandItem().getItem() instanceof BowItem)) {
            if (b.isUsingItem()) b.stopUsingItem();
            return;
        }
        if (!b.isUsingItem()) {
            if (!b.getProjectile(b.getMainHandItem()).isEmpty())
                b.gameMode.useItem(b,b.serverLevel(),b.getMainHandItem(),InteractionHand.MAIN_HAND);
        } else if (b.getTicksUsingItem()>=20) {
            b.releaseUsingItem();
            lab.trace.record("shoot",b,obj("target",lab.key(b.target)));
        }
    }
    private void interact(Bot b,JsonObject args) {
        if(args.has("target")){
            var target=lab.find(str(args,"target"));
            check(b.canInteractWithEntity(target,0) && b.hasLineOfSight(target),"Target out of reach or occluded");
            aim(b,target);
            var hand=flag(args,"offhand",false)?InteractionHand.OFF_HAND:InteractionHand.MAIN_HAND;
            var outcome=b.interactOn(target,hand);
            lab.trace.record("interact",b,obj("target",lab.key(target),"hand",lower(hand),"result",lower(outcome)));
            return;
        }
        var at=Arena.at(args,"pos");
        check(b.canInteractWithBlock(at,0),"Block beyond reach");
        var face=Direction.byName(opt(args,"face","up"));
        check(face!=null,"Invalid block face");
        var hit=new net.minecraft.world.phys.BlockHitResult(
                Vec3.atCenterOf(at).add(Vec3.atLowerCornerOf(face.getNormal()).scale(.5)),face,at,false);
        var result=b.gameMode.useItemOn(b,b.serverLevel(),b.getMainHandItem(),InteractionHand.MAIN_HAND,hit);
        lab.trace.record("interact",b,obj("pos",args.get("pos"),"face",face.getName(),"result",lower(result)));
    }
    JsonObject act(JsonObject args) {
        Entity subject=lab.find(str(args,"id"));
        check(subject instanceof Bot,"Expected scripted player");
        Bot b=(Bot)subject;
        check(b.isAlive(),"Scripted player is dead");
        String action=str(args,"action");
        switch(action) {
            case "use" -> b.gameMode.useItem(b,b.serverLevel(),b.getMainHandItem(),InteractionHand.MAIN_HAND);
            case "interact" -> interact(b,args);
            case "aim" -> aim(b,lab.find(str(args,"target")));
            case "supply" -> {
                var item=BuiltInRegistries.ITEM.getOptional(ResourceLocation.parse(str(args,"type"))).orElseThrow();
                var stack=new ItemStack(item);
                check(!stack.isEmpty(),"Cannot supply air");
                stack.setCount(integer(args,"count",1,stack.getMaxStackSize(),1));
                check(b.getInventory().add(stack),"Inventory full");
            }
            case "dig" -> {
                var at=Arena.at(args,"pos");
                check(b.canInteractWithBlock(at,0),"Block beyond reach");
                var state=lab.level.getBlockState(at);
                check(!state.isAir() && state.getDestroySpeed(lab.level,at)>=0,"Block cannot be removed");
                check(b.gameMode.destroyBlock(at),"Block break rejected");
                lab.trace.record("dig",b,obj("pos",args.get("pos"),"block",state.toString()));
            }
            case "release" -> b.releaseUsingItem();
            case "attack" -> {
                Entity e=lab.find(str(args,"target"));
                check(b.canInteractWithEntity(e,0) && b.hasLineOfSight(e),"Target beyond reach or blocked");
                b.attack(e);
            }
            case "stand","move","circle","melee","fly","glide","ranged" -> {
                Vec3 delta=Set.of("move","fly","glide").contains(action)?xyz(args,"delta",1):Vec3.ZERO;
                Entity target=Set.of("circle","melee","ranged").contains(action)?lab.find(str(args,"target")):null;
                check(target!=b,"Player cannot pursue itself");
                int ticks=integer(args,"ticks",1,36000,20);
                double speed=num(args,"speed",.01,1,.21);
                double distance=num(args,"distance",2,24,9);
                if (action.equals("ranged"))
                    check(b.getMainHandItem().getItem() instanceof BowItem && !b.getProjectile(b.getMainHandItem()).isEmpty(),
                            "Equip a bow and supply arrows first");
                if (action.equals("glide"))
                    check(b.isFallFlying() || b.tryToStartFallFlying(),"Equip elytra and start in the air");
                else if (b.isFallFlying()) b.stopFallFlying();
                if (b.movement.equals("ranged") && b.isUsingItem()) b.stopUsingItem();
                b.distance=distance;
                b.movement=action;b.remaining=ticks;b.target=target;b.velocity=delta;b.speed=speed;
            }
            default -> throw new IllegalArgumentException("Unknown player action "+action);
        }
        lab.trace.record("input",b,args);
        return lab.describe(b);
    }
    void tick() {
        for (var b:bots) {
            if (!b.isAlive()) continue;
            Vec3 prior=b.position();
            // Equivalent of the packet listener's health/inventory work. No client sends movement packets.
            b.doTick();
            b.setPos(prior);
            b.setDeltaMovement(Vec3.ZERO);
            if (b.remaining<=0) continue;
            Vec3 move=b.velocity;
            if (b.target!=null) {
                if (!b.target.isAlive()) {
                    if (b.movement.equals("ranged")) b.stopUsingItem();
                    b.remaining=0;continue;
                }
                var direction=b.target.position().subtract(b.position()).multiply(1,0,1).normalize();
                aim(b,b.target);
                if (b.movement.equals("circle")) move=new Vec3(direction.z,0,-direction.x).scale(b.speed);
                else if (b.movement.equals("ranged")) {
                    double delta=b.distanceTo(b.target)-b.distance;
                    if (Math.abs(delta)>.45) move=direction.scale(Math.copySign(b.speed,delta));
                    ranged(b,Math.abs(delta)<1 && b.hasLineOfSight(b.target));
                }
                else if (b.canInteractWithEntity(b.target,0) && b.hasLineOfSight(b.target)) {
                    if (b.getAttackStrengthScale(.5f)>=.99f) b.attack(b.target);
                    move=Vec3.ZERO;
                } else move=direction.scale(b.speed);
            }
            if (move.lengthSqr()>0 && b.position().add(move).distanceToSqr(ORIGIN)<30*30) {
                b.move(MoverType.SELF,move);
                b.setKnownMovement(move);
                lab.level.getChunkSource().move(b);
            }
            b.remaining--;
            if (b.remaining==0) {
                if (b.movement.equals("ranged") && b.isUsingItem()) b.stopUsingItem();
                if (b.isFallFlying()) b.stopFallFlying();
                b.target=null;b.movement="stand";
            }
        }
    }
}
