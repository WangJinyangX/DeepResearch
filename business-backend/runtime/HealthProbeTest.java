import com.sun.net.httpserver.HttpServer;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

public final class HealthProbeTest {
    private static int cases;
    private static void check(boolean condition, String name) {
        if (!condition) throw new AssertionError(name);
        cases++;
    }
    private static long deadline() { return System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(3500); }
    public static void main(String[] args) throws Exception {
        List<String> calls = new ArrayList<>();
        HealthProbe.Check success = (port, path, end) -> { calls.add(port + path); return true; };
        check(HealthProbe.run(new String[]{"8080","ready-and-health"}, success, deadline()) == 0 && calls.equals(List.of("8080/readyz","8080/health")),"daily requires ready and health");
        calls.clear();
        check(HealthProbe.run(new String[]{"8081","ready"}, success, deadline()) == 2 && calls.isEmpty(),"nginx gateway port is not a backend probe port");
        calls.clear();
        check(HealthProbe.run(new String[]{"8080","ready"}, success, deadline()) == 0 && calls.equals(List.of("8080/readyz")),"cloud and performance ready only");
        calls.clear();
        check(HealthProbe.run(new String[]{"80","ready"}, success, deadline()) == 2 && calls.isEmpty(),"unexpected port rejected");
        check(HealthProbe.run(new String[]{"8080","http://example.test/"}, success, deadline()) == 2 && calls.isEmpty(),"arbitrary URL rejected");
        check(HealthProbe.run(new String[]{"8080","ready","extra"}, success, deadline()) == 2 && calls.isEmpty(),"extra arg rejected");
        check(HealthProbe.run(new String[]{"8080","ready-and-health"},(port,path,end)->{calls.add(path); return false;},deadline()) == 1 && calls.equals(List.of("/readyz")),"ready failure does not call health");
        calls.clear();
        check(HealthProbe.run(new String[]{"8080","ready-and-health"},(port,path,end)->{calls.add(path); return path.equals("/readyz");},deadline()) == 1 && calls.equals(List.of("/readyz","/health")),"second check failure");
        long started=System.nanoTime();
        check(HealthProbe.runBounded(new String[]{"8080","ready"},(p,n,end)->{
            try { Thread.sleep(5000); } catch(InterruptedException ignored) { Thread.currentThread().interrupt(); }
            return true;
        },TimeUnit.MILLISECONDS.toNanos(150)) == 1 && TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-started) < 2500,"whole stuck operation times out");
        check(HealthProbe.runBounded(new String[]{"8080","ready-and-health"},(p,n,end)->{
            if(n.equals("/health")) {
                try { Thread.sleep(5000); } catch(InterruptedException ignored) { Thread.currentThread().interrupt(); }
            }
            return true;
        },TimeUnit.MILLISECONDS.toNanos(300)) == 1,"ready and health share one whole budget");
        HttpServer server = HttpServer.create(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0), 0);
        AtomicInteger status = new AtomicInteger(200);
        AtomicInteger hits = new AtomicInteger();
        AtomicInteger bodyBytes = new AtomicInteger(2);
        AtomicInteger headerDelay = new AtomicInteger();
        AtomicInteger bodyDelay = new AtomicInteger();
        server.createContext("/readyz", ex -> {
            hits.incrementAndGet();
            try { Thread.sleep(headerDelay.get()); } catch(InterruptedException ignored) { Thread.currentThread().interrupt(); }
            if(status.get() == 302) ex.getResponseHeaders().add("Location", "/health");
            byte[] body = new byte[bodyBytes.get()];
            ex.sendResponseHeaders(status.get(), body.length);
            try(var out = ex.getResponseBody()) {
                try { Thread.sleep(bodyDelay.get()); } catch(InterruptedException ignored) { Thread.currentThread().interrupt(); }
                out.write(body);
            }
            catch(java.io.IOException ignored) { /* client correctly terminates oversized test body */ }
        });
        server.createContext("/health", ex -> {hits.incrementAndGet();ex.sendResponseHeaders(200,2); try(var out=ex.getResponseBody()){out.write(new byte[]{'o','k'});} });
        server.start(); int port=server.getAddress().getPort();
        try {
            check(HealthProbe.checkLoopback(port,"/readyz",deadline()),"real loopback 200");
            status.set(503); check(!HealthProbe.checkLoopback(port,"/readyz",deadline()),"real loopback 503 fails");
            status.set(302); int before=hits.get(); check(!HealthProbe.checkLoopback(port,"/readyz",deadline()) && hits.get()==before+1,"real redirect not followed");
            status.set(200); bodyBytes.set(70*1024); check(!HealthProbe.checkLoopback(port,"/readyz",deadline()),"real oversized body fails");
            check(!HealthProbe.checkLoopback(port,"/unrelated",deadline()),"unexpected path rejected");
            bodyBytes.set(2); headerDelay.set(1700);
            check(!HealthProbe.checkLoopback(port,"/readyz",deadline()),"actual slow response header fails");
            headerDelay.set(0);
            // The default loopback server is sequential: wait for the first deliberately slow handler to finish.
            Thread.sleep(900);
            bodyDelay.set(1700);
            check(!HealthProbe.checkLoopback(port,"/readyz",deadline()),"actual slow response body fails");
            bodyDelay.set(0);
            check(!HealthProbe.checkLoopback(port,"/readyz",System.nanoTime()-1),"expired deadline fails closed");
        } finally { server.stop(0); }
        check(!HealthProbe.checkLoopback(port,"/readyz",deadline()),"unavailable loopback fails closed");
        System.out.println("HealthProbe contract cases passed: " + cases);
    }
}
