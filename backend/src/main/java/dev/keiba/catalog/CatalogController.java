package dev.keiba.catalog;

import java.time.LocalDate;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
class CatalogController {

    private final CatalogService service;
    private final RaceSearchService raceSearch;

    CatalogController(CatalogService service, RaceSearchService raceSearch) {
        this.service = service;
        this.raceSearch = raceSearch;
    }

    @GetMapping("/horses")
    Object horses(
        @RequestParam(defaultValue = "") String q,
        @RequestParam(defaultValue = "0") int page,
        @RequestParam(defaultValue = "name") String sort,
        @RequestParam(defaultValue = "asc") String direction
    ) {
        return service.horses(q.trim(), page, sort, direction);
    }

    @GetMapping("/horses/{id}")
    Object horse(@PathVariable Long id) {
        return service.horse(id);
    }

    @GetMapping("/horses/{id}/history")
    Object history(@PathVariable Long id) {
        return service.history(id);
    }

    @GetMapping("/horses/{id}/pedigree")
    Object pedigree(@PathVariable Long id) {
        return service.pedigree(id);
    }

    @GetMapping("/races")
    Object races(
        @RequestParam(defaultValue = "") String q,
        @RequestParam(required = false) LocalDate date,
        @RequestParam(required = false) LocalDate from,
        @RequestParam(required = false) LocalDate to,
        @RequestParam(defaultValue = "") String venue,
        @RequestParam(defaultValue = "") String status,
        @RequestParam(defaultValue = "") String source,
        @RequestParam(defaultValue = "desc") String direction,
        @RequestParam(defaultValue = "0") int page
    ) {
        return raceSearch.search(
            new RaceSearchService.Filters(q.trim(), date, from, to, venue.trim(), status, source),
            page,
            direction
        );
    }

    @GetMapping("/races/venues")
    Object venues() {
        return raceSearch.venues();
    }

    @GetMapping("/races/home")
    Object home() {
        return raceSearch.home();
    }

    @GetMapping("/races/{id}")
    Object race(@PathVariable Long id) {
        return service.race(id);
    }
}
