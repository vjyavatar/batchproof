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
    private static final ObjectMapper JSON = new ObjectMapper().enable(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_READING_DUP_TREE_KEY, com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_TRAILING_TOKENS);

    public static void main(String[] args) {
        try (var context = SpringApplication.run(CommerceReview.class, args)) {
            // Closing the context also shuts down both local MCP subprocesses.
        }
    }

    @Bean
    ApplicationRunner review(List<McpSyncClient> clients) {
        return args -> {
            int passes = Integer.parseInt(System.getenv().getOrDefault("COMMERCE_PASSES","1"));
            if (passes < 1 || passes > 60) throw new IllegalArgumentException("Expected 1 to 60 passes");
            try (var monitor = new Monitor()) {
                if (passes > 1) {
                    int port = monitor.start(Integer.parseInt(System.getenv().getOrDefault("COMMERCE_PORT","8766")));
                    System.out.println("Monitor http://127.0.0.1:" + port + "/");
                }
                var master = new ReviewMaster(() -> read(clients,"verify_batch"),
                    () -> read(clients,"business_status"), new ModelGateway(), monitor::record);
                for (int i = 0; i < passes; i++) {
                    var r = master.review();
                    System.out.printf("batch=%s coverage=%s active=%d result=%s%n",
                        r.batch(),r.coverage(),r.active(),r.result());
                    System.out.printf("advisor=%s hint=%s attempts=%d reservedMicros=%d%n",
                        r.advice().status(),r.advice().hint(),r.advice().attempts(),r.advice().reservedMicros());
                    if (passes > 1) Thread.sleep(5000);
                }
            }
        };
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
