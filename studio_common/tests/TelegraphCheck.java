import studio.embed.Telegraph;

public final class TelegraphCheck {
    // Measure the actual emitted vertices so a sign change in the mesh also fails.
    private static void check(double yaw, int x, int z) {
        double[] sum = new double[2];
        Telegraph.sector(6, yaw, 60, 0xffaa00).draw(.5, (vx, vy, vz, color) -> {
            sum[0] += vx;
            sum[1] += vz;
        });
        if (!(sum[0]*x + sum[1]*z > 0 && Math.abs(sum[0]*z - sum[1]*x) < 1e-8)) {
            throw new AssertionError("Unexpected sector direction at " + yaw);
        }
    }

    public static void main(String[] args) {
        check(90, 1, 0);
        check(Telegraph.fromMinecraftYaw(0), 0, 1);
        check(Telegraph.fromMinecraftYaw(90), -1, 0);
        check(Telegraph.fromMinecraftYaw(180), 0, -1);
        check(Telegraph.fromMinecraftYaw(-90), 1, 0);
    }
}
