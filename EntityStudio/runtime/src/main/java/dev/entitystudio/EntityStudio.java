package dev.entitystudio;

import java.util.*;
import java.util.function.Supplier;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.*;
import net.minecraft.server.level.*;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.*;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.*;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.entity.*;
import net.neoforged.neoforge.event.entity.player.PlayerInteractEvent;
import net.neoforged.neoforge.registries.DeferredRegister;

@Mod(EntityStudio.ID)
public final class EntityStudio {
    public static final String ID="entitystudio";
    private static final DeferredRegister<EntityType<?>> TYPES=DeferredRegister.create(Registries.ENTITY_TYPE,ID);
    public record Entry(Definition def,Supplier<EntityType<StudioMob>> type) {}
    public static final Map<String,Entry> SPECIES=new LinkedHashMap<>();

    public EntityStudio(IEventBus bus) {
        for (String name:Definition.resource("creatures",String[].class)) {
            var def=Definition.resource("catalog/"+name,Definition.class);
            var b=def.body();
            var category=def.behavior().temper().equals("hostile")?MobCategory.MONSTER:MobCategory.CREATURE;
            var type=TYPES.register(name,()->EntityType.Builder.<StudioMob>of((t,w)->new StudioMob(t,w,def),category)
                    .sized(b.width(),b.height()).eyeHeight(b.eye()).clientTrackingRange(10).updateInterval(1).build(def.id()));
            SPECIES.put(def.id(),new Entry(def,type));
        }
        TYPES.register(bus);
        bus.addListener(EntityStudio::attributes);
        bus.addListener(EntityStudio::placements);
        bus.addListener(StudioDebug::connect);
        NeoForge.EVENT_BUS.addListener(EntityStudio::interact);
        NeoForge.EVENT_BUS.addListener(EntityStudio::leave);
    }

    private static void leave(EntityLeaveLevelEvent event) {
        if (!(event.getEntity() instanceof StudioMob mob) || event.getLevel().isClientSide) return;
        var reason=mob.getRemovalReason();
        mob.interrupt(reason==null?"unload":switch(reason) {
            case KILLED -> "death";
            case DISCARDED -> "removed";
            case CHANGED_DIMENSION -> "dimension_change";
            default -> "unload";
        });
    }

    private static void attributes(EntityAttributeCreationEvent e) {
        for (var value:SPECIES.values()) {
            var b=value.def.body();
            e.put(value.type.get(),Mob.createMobAttributes().add(Attributes.MAX_HEALTH,b.health())
                    .add(Attributes.MOVEMENT_SPEED,b.speed()).add(Attributes.ARMOR,b.armor())
                    .add(Attributes.KNOCKBACK_RESISTANCE,b.knockback()).add(Attributes.FOLLOW_RANGE,b.range())
                    .add(Attributes.ATTACK_DAMAGE,value.def.attack().damage()).build());
        }
    }
    private static void placements(RegisterSpawnPlacementsEvent e) {
        for (var value:SPECIES.values()) {
            e.register(value.type.get(),SpawnPlacementTypes.ON_GROUND,Heightmap.Types.MOTION_BLOCKING_NO_LEAVES,
                    (t,w,cause,p,r)->cause!=MobSpawnType.NATURAL && cause!=MobSpawnType.CHUNK_GENERATION
                                      || value.def.spawn().permits(w,p),
                    RegisterSpawnPlacementsEvent.Operation.REPLACE);
        }
    }

    /** Event-driven spawn for a host mod. Caller decides the trigger and how to persist the encounter. */
    public static Optional<StudioMob> spawn(ServerLevel level,String id,Vec3 at,float yaw) {
        var entry=SPECIES.get(id);
        if (entry==null || !level.hasChunkAt(BlockPos.containing(at))) return Optional.empty();
        var mob=entry.type.get().create(level);
        if (mob==null) return Optional.empty();
        mob.moveTo(at,yaw,0);
        mob.setYBodyRot(yaw);
        mob.setYHeadRot(yaw);
        var box=mob.getBoundingBox();
        if (box.minY<level.getMinBuildHeight() || box.maxY>level.getMaxBuildHeight() ||
            !level.getWorldBorder().isWithinBounds(box) || !level.noCollision(mob)
            || !level.getEntities(mob,box,e->e.isPickable() && e.isAlive() && !e.isSpectator()).isEmpty()) return Optional.empty();
        mob.setPersistenceRequired();
        return level.addFreshEntity(mob)?Optional.of(mob):Optional.empty();
    }

    private static String block(Level level,BlockPos p) {
        return BuiltInRegistries.BLOCK.getKey(level.getBlockState(p).getBlock()).toString();
    }
    private static void interact(PlayerInteractEvent.RightClickBlock event) {
        var w=event.getLevel();
        var p=event.getPos();
        var held=event.getItemStack();
        if (held.isEmpty() || event.getEntity().isSpectator()) return;
        var name=BuiltInRegistries.ITEM.getKey(held.getItem()).toString();
        for (var value:SPECIES.values()) {
            var altar=value.def.spawn().altar();
            if (altar==null || !altar.offer().equals(name) || !block(w,p).equals(altar.center())) continue;
            boolean matches=true;
            for (var dir:Direction.Plane.HORIZONTAL)
                if (!block(w,p.relative(dir)).equals(altar.arms())) matches=false;
            if (!matches) continue;
            event.setCanceled(true);
            event.setCancellationResult(InteractionResult.sidedSuccess(w.isClientSide));
            if (!(w instanceof ServerLevel level) || !(event.getEntity() instanceof ServerPlayer player)) return;
            if (!level.getEntitiesOfClass(StudioMob.class,new AABB(p).inflate(24),
                    m->m.isAlive() && m.getType()==value.type.get()).isEmpty()) return;
            Vec3 at=Vec3.atBottomCenterOf(p.above());
            var offset=player.position().subtract(at);
            float yaw=(float)Math.toDegrees(Math.atan2(-offset.x,offset.z));
            spawn(level,value.def.id(),at,yaw).ifPresent(m->{
                if (m.def.boss()!=null && m.def.boss().activation().equals("altar")) m.enableBoss();
                if (!player.isCreative()) held.shrink(1);
                StudioDebug.emit(m,"altar","player",player.getStringUUID());
            });
            return;
        }
    }
}
