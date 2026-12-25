package ai.celesys;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class ModelGatewayTest {
    private HttpServer server;
    private final Map<String,String> config = new HashMap<>();
    private final AtomicInteger calls = new AtomicInteger();
    private volatile String response = answer("CHECK_EVIDENCE");
    private volatile String sent;
    private volatile int status = 200;

    private static String answer(String hint) {
        return "{\"choices\":[{\"message\":{\"content\":\"" + hint + "\"}}]}";
    }

    @BeforeEach void setup() throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                calls.incrementAndGet();
                sent = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                boolean fallback = exchange.getRequestURI().getPath().startsWith("/fallback/");
                if (status == 302) exchange.getResponseHeaders().add("Location", "/fallback/chat/completions");
                exchange.sendResponseHeaders(fallback ? 200 : status, 0);
                if (response.equals("stall")) {
                    try { Thread.sleep(1200); }
                    catch (InterruptedException ex) { Thread.currentThread().interrupt(); }
                }
                String value = fallback ? answer("CHECK_COVERAGE") : response;
                exchange.getResponseBody().write(value.getBytes(StandardCharsets.UTF_8));
            }
        });
        server.start();
        route("PRIMARY", "7");
        config.put("BATCHPROOF_AI_BUDGET_MICROS", "10");
    }

    @AfterEach void cleanup() { server.stop(0); }

    private void route(String name, String reserve) {
        String key = "BATCHPROOF_AI_" + name + "_";
        config.put(key+"URL", "http://127.0.0.1:" + server.getAddress().getPort()
            + "/" + name.toLowerCase(java.util.Locale.ROOT) + "/chat/completions");
        config.put(key+"MODEL", "fixture");
        config.put(key+"RESERVE_MICROS", reserve);
    }

    private ModelGateway.Advice run(String signal) {
        return new ModelGateway(config::get, 2000).advise(signal);
    }

    @Test void disabledAndInvalidInputAreOffline() {
        assertEquals("DISABLED", new ModelGateway(k -> null, 1000).advise("REVIEW").status());
        assertEquals("INVALID_SIGNAL", run("private record").status());
        config.remove("BATCHPROOF_AI_BUDGET_MICROS");
        assertEquals("INVALID_CONFIG", run("REVIEW").status());
        assertEquals(0, calls.get());
    }

    @Test void invalidRoutesAndUnpricedRemoteAreOffline() {
        for (String url : new String[]{"http://example.org/chat/completions",
                "http://user@127.0.0.1/chat/completions", "https://example.org/chat/completions?token=x",
                "https://example.org/chat/completions"}) {
            config.put("BATCHPROOF_AI_PRIMARY_URL", url);
            config.put("BATCHPROOF_AI_PRIMARY_RESERVE_MICROS", "0");
            assertEquals("INVALID_CONFIG", run("REVIEW").status());
        }
    }

    @Test void exactSignalsAndOutputOnly() {
        assertEquals(new ModelGateway.Advice("ADVISORY","CHECK_EVIDENCE",1,7), run("REVIEW"));
        assertTrue(sent.contains("\"content\":\"REVIEW\""));
        assertTrue(sent.contains("\"max_tokens\":16"));
        response = answer("MONITOR");
        assertEquals("MONITOR", run("NO_FLAGS").hint());
        assertEquals("NONE", run("REVIEW").hint());
    }

    @Test void failedAttemptRetainsReservationAndFallbackCannotExceedBudget() {
        route("FALLBACK", "4");
        status = 503;
        assertEquals(new ModelGateway.Advice("UNAVAILABLE","NONE",1,7), run("REVIEW"));
        route("FALLBACK", "3");
        assertEquals(new ModelGateway.Advice("ADVISORY","CHECK_COVERAGE",2,10), run("REVIEW"));
        assertEquals(3, calls.get());
    }

    @Test void sixtyPassesShareReservationsIncludingFailures() {
        var gateway = new ModelGateway(config::get, 2000);
        config.put("BATCHPROOF_AI_BUDGET_MICROS", "14");
        status = 503;
        assertEquals(new ModelGateway.Advice("UNAVAILABLE","NONE",1,7), gateway.advise("REVIEW"));
        status = 200;
        assertEquals(new ModelGateway.Advice("ADVISORY","CHECK_EVIDENCE",1,7), gateway.advise("REVIEW"));
        for (int i = 2; i < 60; i++) {
            assertEquals(new ModelGateway.Advice("BUDGET_LIMIT","NONE",0,0), gateway.advise("REVIEW"));
        }
        assertEquals(2, calls.get());
    }

    @Test void skipsUnaffordableRoute() {
        config.put("BATCHPROOF_AI_BUDGET_MICROS", "3");
        assertEquals(new ModelGateway.Advice("BUDGET_LIMIT","NONE",0,0), run("REVIEW"));
        route("FALLBACK","3");
        assertEquals(new ModelGateway.Advice("ADVISORY","CHECK_COVERAGE",1,3), run("REVIEW"));
        assertEquals(1, calls.get());
    }

    @Test void rejectsRedirectAndOversizedOrUntrustedAnswers() {
        status = 302;
        assertEquals("NONE", run("REVIEW").hint());
        assertEquals(1, calls.get());
        status = 200;
        for (String bad : new String[]{" ".repeat(16385) + answer("CHECK_EVIDENCE"),
                answer("CHECK_EVIDENCE") + "{}", answer("APPROVE"), answer("CHECK_EVIDENCE plus text"),
                answer("CHECK_EVIDENCE").replace("\"content\"", "\"tool_calls\":[],\"content\"")}) {
            response = bad;
            assertEquals(new ModelGateway.Advice("UNAVAILABLE","NONE",1,7), run("REVIEW"));
        }
    }

    @Test void stalledResponseHasDeadline() {
        response = "stall";
        assertEquals(new ModelGateway.Advice("UNAVAILABLE","NONE",1,7),
                     new ModelGateway(config::get, 150).advise("REVIEW"));
    }
}
