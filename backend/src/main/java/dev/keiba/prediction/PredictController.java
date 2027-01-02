package dev.keiba.prediction;

import org.springframework.web.bind.annotation.*;

@RestController
class PredictController {

    private final PredictService service;

    PredictController(PredictService service) {
        this.service = service;
    }

    @PostMapping("/api/races/{id}/prediction")
    Object predict(@PathVariable Long id) {
        return service.predict(id);
    }

    @GetMapping("/api/races/prediction-model")
    Object modelInfo() {
        return service.modelInfo();
    }
}
