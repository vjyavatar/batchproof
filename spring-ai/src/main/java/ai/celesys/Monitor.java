package ai.celesys;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.util.ArrayDeque;
import java.util.List;

final class Monitor implements AutoCloseable {
    private final ArrayDeque<ReviewMaster.Event> events = new ArrayDeque<>();
    private final ObjectMapper json = new ObjectMapper();
    private HttpServer server;

    synchronized void record(ReviewMaster.Event e) {
        if (events.size() == 150) events.removeFirst();
        events.addLast(e);
    }

    synchronized List<ReviewMaster.Event> recent() { return List.copyOf(events); }

    int start(int port) throws IOException {
        byte[] page;
        try (var stream = Monitor.class.getResourceAsStream("/monitor.html")) {
            page = stream.readAllBytes();
        }
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 8);
        int bound = server.getAddress().getPort();
        server.createContext("/", exchange -> {
            try (exchange) {
                var path = exchange.getRequestURI().getPath();
                boolean feed = path.equals("/events");
                if (!"GET".equals(exchange.getRequestMethod()) || !(feed || path.equals("/"))
                    || !("127.0.0.1:" + bound).equals(exchange.getRequestHeaders().getFirst("Host"))) {
                    exchange.sendResponseHeaders(403,-1);
                    return;
                }
                byte[] body = feed ? json.writeValueAsBytes(recent()) : page;
                var headers = exchange.getResponseHeaders();
                headers.set("Content-Type",(feed ? "application/json" : "text/html") + "; charset=utf-8");
                headers.set("Cache-Control","no-store");
                headers.set("X-Content-Type-Options","nosniff");
                headers.set("Content-Security-Policy","default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'");
                exchange.sendResponseHeaders(200,body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        return bound;
    }

    public void close() { if (server != null) server.stop(0); }
}
