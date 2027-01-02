package dev.keiba.prediction;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.sun.net.httpserver.HttpServer;
import dev.keiba.common.ApiException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.junit.jupiter.api.Test;

class PredictServiceTest {

    static volatile String lastRequest = "";

    PredictService.Prediction call(String response) throws Exception {
        return call(response, 0);
    }

    PredictService.Prediction call(String response, long delay) throws Exception {
        return call(response, delay, 8L);
    }

    PredictService.Prediction call(String response, long delay, Long raceId) throws Exception {
        return call(response, delay, raceId, 200);
    }

    PredictService.Prediction call(String response, long delay, Long raceId, int status) throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/predict", exchange -> {
            lastRequest = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            if (delay > 0) {
                try {
                    Thread.sleep(delay);
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                }
            }
            byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            try (var output = exchange.getResponseBody()) {
                output.write(bytes);
            }
        });
        server.start();
        try {
            var features = mock(PredictionFeatures.class);
            when(features.forRace(8L)).thenReturn(
                new PredictionFeatures.Input(
                    Map.of(1L, "Horse"),
                    List.of(new PredictService.Features(1L, 4, 3, 1600)),
                    false,
                    null
                )
            );
            when(features.forRace(9L)).thenReturn(
                new PredictionFeatures.Input(
                    Map.of(1L, "Horse"),
                    List.of(),
                    true,
                    new PredictService.RealRequest(
                        "1",
                        "2022-02-20",
                        1200,
                        List.of(
                            new PredictService.RealHorse(
                                1L,
                                "0044233",
                                56.0,
                                502,
                                11,
                                "2019-04-07",
                                "수",
                                "안토니오",
                                "최용구"
                            )
                        )
                    )
                )
            );
            return new PredictService(features, "http://127.0.0.1:" + server.getAddress().getPort()).predict(raceId);
        } finally {
            server.stop(0);
        }
    }

    @Test
    void rejectsMalformedModelResponses() throws Exception {
        for (String body : List.of(
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"score\":0.5}]}",
            "null",
            "{}",
            "{\"modelKind\":\"other\",\"scores\":[]}",
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[null]}",
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":1}]}",
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":2,\"score\":0.5}]}",
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":1,\"score\":1.5}]}"
        )) {
            ApiException error = assertThrows(ApiException.class, () -> call(body), body);
            assertEquals(503, error.status());
        }
    }

    @Test
    void timesOutSlowModel() {
        var error = assertThrows(ApiException.class, () -> call("{}", 4000));
        assertEquals(503, error.status());
    }

    @Test
    void realRacesUseTheRealDataEndpointAndCarryModelInfo() throws Exception {
        var ok = call(
            ("{\"modelKind\":\"real_data_experiment\",\"cutoffDate\":\"2025-12-28\",\"firstDate\":\"2025-01-04\",\"trainingRaces\":1018,\"holdoutMetrics\":{\"rocAuc\":0.738},\"marketBaselineMetrics\":{\"rocAuc\":0.791},\"modelVersion\":\"%s\",\"historyCutoffDate\":\"2027-01-01\",\"historyVersion\":\"embedded\",\"supportedMeets\":[\"1\"],\"scores\":[{\"horseId\":1,\"score\":0.4,\"knownStarts\":3}]}").formatted("a".repeat(64)),
            0,
            9L
        );
        assertTrue(
            lastRequest.contains("\"raceDate\":\"2022-02-20\"") && lastRequest.contains("\"birthDate\":\"2019-04-07\""),
            lastRequest
        );
        assertEquals("real_data_experiment", ok.modelKind());
        assertEquals(3, ok.scores().getFirst().knownStarts());
        assertEquals("2025-12-28", ok.info().cutoffDate());
        assertEquals("2027-01-01", ok.info().historyCutoffDate());
        assertEquals(List.of("1"), ok.info().supportedMeets());
        assertEquals(0.738, ok.info().holdoutMetrics().get("rocAuc"));
        assertTrue(ok.disclaimer().contains("시장 정보"));
        for (String body : List.of(
            "{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":1,\"score\":0.4}]}",
            "{\"modelKind\":\"real_data_experiment\",\"scores\":[{\"horseId\":1,\"score\":0.4}]}"
        )) {
            assertEquals(503, assertThrows(ApiException.class, () -> call(body, 0, 9L)).status());
        }
        assertNull(call("{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":1,\"score\":0.25}]}").info());
    }

    @Test
    void unsupportedTracksAndBrokenHistoryAreNotReturnedAsScores() {
        assertEquals(400, assertThrows(ApiException.class, () -> call("{}", 0, 9L, 400)).status());
        var history = assertThrows(ApiException.class, () -> call("{}", 0, 9L, 409));
        assertEquals(503, history.status());
        assertTrue(history.getMessage().contains("전적 이력"));
    }

    @Test
    void acceptsValidModelResponse() throws Exception {
        assertEquals(
            0.25,
            call("{\"modelKind\":\"synthetic_experiment\",\"scores\":[{\"horseId\":1,\"score\":0.25}]}")
                .scores()
                .getFirst()
                .score()
        );
    }
}
