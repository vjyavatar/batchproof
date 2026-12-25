package ai.celesys;

import java.util.List;
import java.util.Map;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.modelcontextprotocol.client.McpSyncClient;
import io.modelcontextprotocol.spec.McpSchema;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

/** Synthetic demo. Report two independent signals, never authorize a payment. */
@SpringBootApplication
public class CommerceReview {
    private static final ObjectMapper JSON = new ObjectMapper();

    public static void main(String[] args) {
        try (var context = SpringApplication.run(CommerceReview.class, args)) {
            // Closing the context also shuts down both local MCP subprocesses.
        }
    }

    @Bean
    ApplicationRunner review(List<McpSyncClient> clients) {
        return args -> {
            var batch = read(clients, "verify_batch");
            var shop = read(clients, "business_status");
            var total = batch.path("total");
            boolean complete = "VERIFIED".equals(batch.path("status").asText())
                && total.isIntegralNumber() && total.asLong() > 0
                && total.equals(batch.path("verified"))
                && batch.path("issues").isObject() && batch.path("issues").isEmpty();
            var incidents = shop.path("incidents");
            if (!incidents.isArray()) throw new IllegalStateException("Missing incidents");
            int active = 0;
            for (var item : incidents) {
                if (!"resolved".equals(item.path("state").asText())) active++;
            }
            boolean fresh = covered(shop, "payments") && covered(shop, "orders");
            System.out.printf("batch=%s coverage=%s active=%d result=%s%n",
                complete ? "VERIFIED" : "REVIEW", fresh ? "FRESH" : "UNKNOWN", active,
                complete && fresh && active == 0 ? "NO_FLAGS" : "REVIEW");
        };
    }

    private static boolean covered(JsonNode shop, String name) {
        var coverage = shop.path("sources").path(name).path("coverage_fresh");
        return coverage.isBoolean() && coverage.booleanValue();
    }

    private static JsonNode read(List<McpSyncClient> clients, String name) throws Exception {
        var matches = clients.stream().filter(c -> c.listTools().tools().stream()
            .anyMatch(tool -> tool.name().equals(name))).toList();
        if (matches.size() != 1) throw new IllegalStateException("Expected one provider for " + name);
        var result = matches.getFirst().callTool(new McpSchema.CallToolRequest(name, Map.of()));
        if (Boolean.TRUE.equals(result.isError()) || result.content().size() != 1
                || !(result.content().getFirst() instanceof McpSchema.TextContent text)) {
            throw new IllegalStateException("Invalid response from " + name);
        }
        var value = JSON.readTree(text.text());
        if (value == null || !value.isObject() || (name.equals("verify_batch")
                && !List.of("VERIFIED", "REVIEW").contains(value.path("status").asText()))) {
            throw new IllegalStateException("Missing data from " + name);
        }
        return value;
    }
}
