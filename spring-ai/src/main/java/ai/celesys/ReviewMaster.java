package ai.celesys;

import com.fasterxml.jackson.databind.JsonNode;
import java.util.UUID;
import java.time.Instant;
import java.util.function.Consumer;
import java.util.concurrent.TimeUnit;

/** Coordinates two independent evidence checks. No write or approval tool is available. */
public final class ReviewMaster {
    @FunctionalInterface public interface Tool { JsonNode read() throws Exception; }
    public record Event(String run, String agent, String status, long ms, String at,
                        int attempts, long reservedMicros) {}
    public record Report(String batch, String coverage, int active, String result,
                         ModelGateway.Advice advice) {}
    private final Tool batch;
    private final Tool business;
    private final ModelGateway gateway;
    private final Consumer<Event> sink;

    public ReviewMaster(Tool batch, Tool business, ModelGateway gateway, Consumer<Event> sink) {
        this.batch = batch;
        this.business = business;
        this.gateway = gateway;
        this.sink = sink;
    }

    private static final class BatchAgent {
        static boolean verified(JsonNode data) {
            var total = data.path("total");
            return "VERIFIED".equals(data.path("status").textValue())
                && total.isIntegralNumber() && total.canConvertToInt() && total.intValue() > 0
                && total.equals(data.path("verified")) && !data.has("error")
                && data.path("issues").isObject() && data.path("issues").isEmpty();
        }
    }

    private record BusinessAgent(boolean fresh, int active) {
        static BusinessAgent inspect(JsonNode data) {
            var incidents = data.path("incidents");
            if (!incidents.isArray() || data.has("error")) throw new IllegalArgumentException();
            int active = 0;
            for (var item : incidents) {
                if (!"resolved".equals(item.path("state").textValue())) active++;
            }
            return new BusinessAgent(covered(data,"payments") && covered(data,"orders"), active);
        }
        static boolean covered(JsonNode data, String name) {
            var flag = data.path("sources").path(name).path("coverage_fresh");
            return flag.isBoolean() && flag.booleanValue();
        }
    }

    private record Trace(String id, Consumer<Event> sink) {
        void emit(String agent, String state, long start) {
            sink.accept(new Event(id, agent, state, elapsed(start), Instant.now().toString(), 0, 0));
        }
        long elapsed(long start) {
            return TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
        }
    }

    /** A missing specialist or malformed result cannot produce NO_FLAGS. */
    public Report review() {
        var trace = new Trace(UUID.randomUUID().toString(), sink);
        long start = System.nanoTime();
        trace.emit("Master","STARTED",start);
        boolean verified = false;
        var check = new BusinessAgent(false,-1);
        long step = System.nanoTime();
        trace.emit("BatchProof","STARTED",step);
        try {
            verified = BatchAgent.verified(batch.read());
            trace.emit("BatchProof",verified ? "VERIFIED" : "REVIEW",step);
        } catch (Exception ex) {
            trace.emit("BatchProof","ERROR",step);
        }
        step = System.nanoTime();
        trace.emit("OpenBusinessGuard","STARTED",step);
        try {
            check = BusinessAgent.inspect(business.read());
            trace.emit("OpenBusinessGuard",check.fresh && check.active == 0 ? "NO_FLAGS" : "REVIEW",step);
        } catch (Exception ex) {
            trace.emit("OpenBusinessGuard","ERROR",step);
        }
        step = System.nanoTime();
        String result = verified && check.fresh && check.active == 0 ? "NO_FLAGS" : "REVIEW";
        trace.emit("Guardrails",result,step);
        step = System.nanoTime();
        trace.emit("Advisor","STARTED",step);
        var advice = gateway.advise(result);
        sink.accept(new Event(trace.id,"Advisor",advice.status(),trace.elapsed(step),
                   Instant.now().toString(),advice.attempts(),advice.reservedMicros()));
        trace.emit("Master",result,start);
        return new Report(verified ? "VERIFIED" : "REVIEW",check.fresh ? "FRESH" : "UNKNOWN",
                          check.active,result,advice);
    }
}
