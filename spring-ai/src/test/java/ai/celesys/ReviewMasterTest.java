package ai.celesys;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.net.URI;
import java.net.http.*;
import java.util.ArrayList;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ReviewMasterTest {
    static final ObjectMapper JSON = new ObjectMapper();
    static final String GOOD = """
        {"status":"VERIFIED","total":2,"verified":2,"issues":{}}
        """;
    static final String OK = """
        {"incidents":[],"sources":{"payments":{"coverage_fresh":true},"orders":{"coverage_fresh":true}}}
        """;
    final ArrayList<ReviewMaster.Event> events = new ArrayList<>();
    final ModelGateway offline = new ModelGateway(k -> null, 500);
    ReviewMaster.Report check(String batch, String business) {
        return new ReviewMaster(() -> JSON.readTree(batch), () -> JSON.readTree(business),
            offline, events::add).review();
    }
    @Test void verifiedRequiresBothSpecialists() {
        assertEquals("NO_FLAGS",check(GOOD,OK).result());
        assertEquals("Master",events.getFirst().agent());
        assertEquals("NO_FLAGS",events.getLast().status());
        assertEquals(1,events.stream().map(ReviewMaster.Event::run).distinct().count());
        assertEquals(5,events.stream().map(ReviewMaster.Event::agent).distinct().count());
        assertEquals("REVIEW",check(GOOD,OK.replace("true","false")).result());
        assertEquals("REVIEW",check(GOOD,OK.replace("true","\"true\"")).result());
        assertEquals("REVIEW",check(GOOD,OK.replace("[]","[{}]")).result());
        assertEquals("REVIEW",check(GOOD,OK.replace("[]","[{\"state\":\"reviewed\"}]")).result());
        assertEquals("NO_FLAGS",check(GOOD,OK.replace("[]","[{\"state\":\"resolved\"}]")).result());
    }
    @Test void rejectsContradictoryOrPartialEvidence() {
        for (var bad : new String[]{"{}", "null", "bad-json", GOOD.replace("2","0"),
            GOOD.replace("2","2.5"),GOOD.replace("{}", "{\"missing\":1}"),
            GOOD.replace("total\":2","total\":3"),GOOD.replace("VERIFIED","REVIEW")})
            assertEquals("REVIEW",check(bad,OK).result());
        assertEquals("REVIEW",check(GOOD,"{}").result());
        assertEquals("REVIEW",check(GOOD,"null").result());
    }
    @Test void toolFailureIsPrivateAndDoesNotSkipOtherChecks() throws Exception {
        var report = new ReviewMaster(() -> { throw new Exception("customer42"); },
            () -> JSON.readTree(OK),offline,events::add).review();
        assertEquals("REVIEW",report.result());
        assertEquals("FRESH",report.coverage());
        assertTrue(events.stream().anyMatch(e -> e.status().equals("ERROR")));
        assertFalse(JSON.writeValueAsString(events).contains("customer42"));
    }
    @Test void liveMonitorExposesOnlyBoundedEvents() throws Exception {
        try (var monitor = new Monitor(); var client = HttpClient.newHttpClient()) {
            var root = "http://127.0.0.1:" + monitor.start(0);
            var request = HttpRequest.newBuilder(URI.create(root+"/events")).build();
            var reader = HttpResponse.BodyHandlers.ofString();
            assertEquals("[]",client.send(request,reader).body());
            var master = new ReviewMaster(() -> JSON.readTree(GOOD),() -> JSON.readTree(OK),offline,monitor::record);
            for (int i=0;i<20;i++) master.review();
            var feed = client.send(request,reader);
            assertEquals("no-store",feed.headers().firstValue("Cache-Control").orElse(""));
            var data = JSON.readTree(feed.body());
            assertEquals(150,data.size());
            assertEquals("NO_FLAGS",data.get(149).get("status").asText());
            assertEquals(403,client.send(HttpRequest.newBuilder(request.uri()).POST(
                HttpRequest.BodyPublishers.noBody()).build(),reader).statusCode());
            assertEquals(200,client.send(HttpRequest.newBuilder(URI.create(root+"/")).build(),reader).statusCode());
        }
    }
}
