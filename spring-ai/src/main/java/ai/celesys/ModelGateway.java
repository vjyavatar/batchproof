package ai.celesys;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.ProxySelector;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Flow;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Function;

/** Optional advisory routing. The deterministic decision is never replaced. */
public final class ModelGateway {
    public record Advice(String status, String hint, int attempts, long reservedMicros) {}
    private record Route(URI url, String model, long reserve, String key) {}
    private static final ObjectMapper JSON = new ObjectMapper()
        .enable(DeserializationFeature.FAIL_ON_READING_DUP_TREE_KEY)
        .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private static final String PREFIX = "BATCHPROOF_AI_";
    private static final int MAX_BYTES = 16_384;
    private final Function<String,String> env;
    private final int timeoutMs;
    private long runReserved;

    public ModelGateway() { this(System::getenv, 4_000); }

    ModelGateway(Function<String,String> env, int timeoutMs) {
        this.env = env;
        this.timeoutMs = timeoutMs;
    }

    private static final class Client {
        static final HttpClient HTTP = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2)).proxy(ProxySelector.of(null))
            .followRedirects(HttpClient.Redirect.NEVER).build();
    }

    private static long micros(String value) {
        if (value == null || !value.matches("[0-9]{1,19}")) throw new IllegalArgumentException();
        return Long.parseLong(value);
    }

    private Route route(String name) {
        String base = PREFIX + name + "_";
        String endpoint = env.apply(base + "URL");
        String model = env.apply(base + "MODEL");
        String amount = env.apply(base + "RESERVE_MICROS");
        String key = env.apply(base + "KEY");
        if (endpoint == null && model == null && amount == null && key == null) return null;
        if (endpoint == null || model == null || !model.matches("[a-zA-Z0-9_.:/-]{1,128}"))
            throw new IllegalArgumentException();
        URI url = URI.create(endpoint);
        long reserve = micros(amount);
        boolean local = "127.0.0.1".equals(url.getHost()) || "[::1]".equals(url.getHost());
        if (url.getHost() == null || url.getUserInfo() != null || url.getQuery() != null
                || url.getFragment() != null || url.getPort() > 65535 || url.getPort() == 0
                || !url.getPath().endsWith("/chat/completions")
                || !("https".equals(url.getScheme()) || local && "http".equals(url.getScheme()))
                || (!local && reserve == 0) || (key != null && !key.matches("[!-~]{1,4096}")))
            throw new IllegalArgumentException();
        return new Route(url, model, reserve, key);
    }

    public synchronized Advice advise(String signal) {
        if (!"REVIEW".equals(signal) && !"NO_FLAGS".equals(signal))
            return new Advice("INVALID_SIGNAL", "NONE", 0, 0);
        Route primary, fallback;
        long budget;
        try {
            primary = route("PRIMARY");
            fallback = route("FALLBACK");
            if (primary == null && fallback == null) return new Advice("DISABLED", "NONE", 0, 0);
            if (primary == null) throw new IllegalArgumentException();
            budget = micros(env.apply(PREFIX + "BUDGET_MICROS"));
        } catch (IllegalArgumentException ex) {
            return new Advice("INVALID_CONFIG", "NONE", 0, 0);
        }
        int attempts = 0;
        long reserved = 0;
        String status = "BUDGET_LIMIT";
        for (Route route : new Route[]{primary, fallback}) {
            if (route == null || route.reserve > budget - runReserved) continue;
            runReserved += route.reserve; // A failed request might still be billed.
            reserved += route.reserve;
            attempts++;
            try {
                String hint = request(route, signal);
                return new Advice("ADVISORY", hint, attempts, reserved);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                return new Advice("INTERRUPTED", "NONE", attempts, reserved);
            } catch (IOException | ExecutionException | TimeoutException | RuntimeException ex) {
                status = "UNAVAILABLE"; // Never surface provider bodies, keys or model text.
            }
        }
        return new Advice(status, "NONE", attempts, reserved);
    }

    private String request(Route route, String signal)
            throws IOException, ExecutionException, TimeoutException, InterruptedException {
        var allowed = "REVIEW".equals(signal)
            ? List.of("CHECK_EVIDENCE", "CHECK_COVERAGE") : List.of("MONITOR");
        var messages = List.of(
            Map.of("role", "system", "content", "Return one exact advisory code. Allowed codes: "
                + String.join(", ", allowed)),
            Map.of("role", "user", "content", signal));
        var body = JSON.writeValueAsBytes(Map.of("model", route.model, "messages", messages,
                                                    "max_tokens", 16, "stream", false));
        var builder = HttpRequest.newBuilder(route.url).timeout(Duration.ofMillis(timeoutMs))
            .header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofByteArray(body));
        if (route.key != null) builder.header("Authorization", "Bearer " + route.key);
        var pending = Client.HTTP.sendAsync(builder.build(), info -> new BoundedResponse());
        HttpResponse<byte[]> response;
        try {
            response = pending.get(timeoutMs, TimeUnit.MILLISECONDS);
        } finally {
            pending.cancel(true);
        }
        if (response.statusCode() != 200) throw new IOException();
        var choices = JSON.readTree(response.body()).path("choices");
        var message = choices.path(0).path("message");
        String hint = message.path("content").textValue();
        if (!choices.isArray() || choices.size() != 1 || message.hasNonNull("tool_calls")
                || message.hasNonNull("function_call") || hint == null || !allowed.contains(hint))
            throw new IOException();
        return hint;
    }

    /** Limit the bytes while receiving, even for chunked responses without Content-Length. */
    private static final class BoundedResponse implements HttpResponse.BodySubscriber<byte[]> {
        private final CompletableFuture<byte[]> body = new CompletableFuture<>();
        private final ByteArrayOutputStream data = new ByteArrayOutputStream();
        private Flow.Subscription subscription;
        public CompletableFuture<byte[]> getBody() { return body; }
        public void onSubscribe(Flow.Subscription sub) {
            subscription = sub;
            sub.request(1);
        }
        public void onNext(List<ByteBuffer> buffers) {
            for (ByteBuffer buffer : buffers) {
                if (buffer.remaining() > MAX_BYTES - data.size()) {
                    body.completeExceptionally(new IOException());
                    subscription.cancel();
                    return;
                }
                byte[] bytes = new byte[buffer.remaining()];
                buffer.get(bytes);
                data.writeBytes(bytes);
            }
            subscription.request(1);
        }
        public void onError(Throwable ex) { body.completeExceptionally(ex); }
        public void onComplete() { body.complete(data.toByteArray()); }
    }
}
