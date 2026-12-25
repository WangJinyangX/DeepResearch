import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URI;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/** A standalone, bounded loopback probe for the shell-free business runtime. */
public final class HealthProbe {
    private static final long BUDGET_NANOS = TimeUnit.MILLISECONDS.toNanos(3500);
    private static final int MAX_RESPONSE_BYTES = 64 * 1024;

    private HealthProbe() {}

    @FunctionalInterface
    interface Check {
        boolean test(int port, String path, long deadline);
    }

    static int run(String[] args, Check check, long deadline) {
        if (args.length != 2 || !args[0].equals("8080")) {
            return 2;
        }
        boolean both = args[1].equals("ready-and-health");
        if (!both && !args[1].equals("ready")) {
            return 2;
        }
        int port = Integer.parseInt(args[0]);
        if (!check.test(port, "/readyz", deadline)) {
            return 1;
        }
        return !both || check.test(port, "/health", deadline) ? 0 : 1;
    }

    private static int remainingMillis(long deadline, int limit) {
        return (int) Math.min(limit, Math.max(0, TimeUnit.NANOSECONDS.toMillis(deadline - System.nanoTime())));
    }

    // This method is also exercised against an ephemeral loopback server in the isolated test.
    static boolean checkLoopback(int port, String path, long deadline) {
        if (port < 1 || port > 65535 || !(path.equals("/readyz") || path.equals("/health"))) {
            return false;
        }
        HttpURLConnection connection = null;
        try {
            int connectTimeout = remainingMillis(deadline, 750);
            int readTimeout = remainingMillis(deadline, 1000);
            if (connectTimeout == 0 || readTimeout == 0) {
                return false;
            }
            // No DNS lookup, arbitrary URL, environment proxy, or health redirect is allowed.
            URI uri = URI.create("http://127.0.0.1:" + port + path);
            connection = (HttpURLConnection) uri.toURL().openConnection(Proxy.NO_PROXY);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestMethod("GET");
            connection.setConnectTimeout(connectTimeout);
            connection.setReadTimeout(readTimeout);
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                return false;
            }
            try (InputStream in = connection.getInputStream()) {
                byte[] buf = new byte[4096];
                int total = 0;
                while (true) {
                    int timeout = remainingMillis(deadline, 1000);
                    if (timeout == 0) {
                        return false;
                    }
                    connection.setReadTimeout(timeout);
                    int read = in.read(buf);
                    if (read < 0) {
                        return remainingMillis(deadline, 1) > 0;
                    }
                    total += read;
                    if (total > MAX_RESPONSE_BYTES) {
                        return false;
                    }
                }
            }
        } catch (Exception failure) {
            return false;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    static int runBounded(String[] args, Check check, long budgetNanos) {
        if (budgetNanos <= 0) {
            return 1;
        }
        long deadline = System.nanoTime() + budgetNanos;
        ExecutorService executor = Executors.newSingleThreadExecutor(task -> {
            Thread thread = new Thread(task, "deepresearch-health-probe");
            thread.setDaemon(true);
            return thread;
        });
        Future<Integer> result = executor.submit(() -> run(args, check, deadline));
        try {
            long remaining = deadline - System.nanoTime();
            return remaining <= 0 ? 1 : result.get(remaining, TimeUnit.NANOSECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            return 1;
        } catch (ExecutionException | TimeoutException failure) {
            return 1;
        } finally {
            result.cancel(true);
            executor.shutdownNow();
        }
    }

    public static void main(String[] args) {
        System.exit(runBounded(args, HealthProbe::checkLoopback, BUDGET_NANOS));
    }
}
