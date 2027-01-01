package dev.keiba.catalog;

import dev.keiba.common.ApiException;
import jakarta.persistence.criteria.Predicate;
import java.time.Clock;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.data.jpa.domain.Specification;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Transactional(readOnly = true)
class RaceSearchService {

    private final RaceRepository races;
    private final CatalogService catalog;
    private final Clock clock;

    RaceSearchService(RaceRepository races, CatalogService catalog, Clock clock) {
        this.races = races;
        this.catalog = catalog;
        this.clock = clock;
    }

    record Filters(
        String q,
        LocalDate date,
        LocalDate from,
        LocalDate to,
        String venue,
        String status,
        String source
    ) {}

    record Home(
        LocalDate asOfDate,
        String timeZone,
        long totalRaces,
        List<CatalogService.RaceView> upcoming,
        List<CatalogService.RaceView> recentResults
    ) {}

    CatalogService.PageView<CatalogService.RaceView> search(Filters filters, int page, String direction) {
        validate(filters, page, direction);
        var result = races.findAll(matching(filters), PageRequest.of(page, 20, order(direction)));
        return new CatalogService.PageView<>(
            result.getContent().stream().map(catalog::view).toList(),
            result.getNumber(),
            result.getTotalPages(),
            result.getTotalElements()
        );
    }

    List<String> venues() {
        return races.venues();
    }

    Home home() {
        LocalDate today = LocalDate.now(clock.withZone(ZoneId.of("Asia/Seoul")));
        var upcoming = new Filters("", null, today, null, "", "SCHEDULED", "");
        var recent = new Filters("", null, null, today, "", "OFFICIAL", "");
        return new Home(
            today,
            "Asia/Seoul",
            races.count(),
            races
                .findAll(matching(upcoming), PageRequest.of(0, 3, order("asc")))
                .getContent()
                .stream()
                .map(catalog::view)
                .toList(),
            races
                .findAll(matching(recent), PageRequest.of(0, 3, order("desc")))
                .getContent()
                .stream()
                .map(catalog::view)
                .toList()
        );
    }

    private static Sort order(String direction) {
        return Sort.by(Sort.Direction.fromString(direction), "raceDate", "startTime", "id");
    }

    private static void validate(Filters f, int page, String direction) {
        if (
            page < 0 ||
            page > 100000 ||
            f.q().length() > 150 ||
            f.venue().length() > 100 ||
            !Set.of("asc", "desc").contains(direction) ||
            !Set.of("", "SCHEDULED", "RUNNING", "OFFICIAL", "CANCELLED", "VOID").contains(f.status()) ||
            !Set.of("", "KRA", "SYNTHETIC", "OTHER").contains(f.source())
        ) {
            throw new ApiException(400, "검색 조건을 확인하세요.");
        }
        if (f.from() != null && f.to() != null && f.from().isAfter(f.to())) {
            throw new ApiException(400, "시작일은 종료일보다 늦을 수 없습니다.");
        }
    }

    private static Specification<Race> matching(Filters f) {
        return (root, query, cb) -> {
            var predicates = new ArrayList<Predicate>();
            if (!f.q().isEmpty()) {
                String literal = f
                    .q()
                    .toLowerCase(Locale.ROOT)
                    .replace("\\", "\\\\")
                    .replace("%", "\\%")
                    .replace("_", "\\_");
                predicates.add(cb.like(cb.lower(root.get("name")), "%" + literal + "%", '\\'));
            }
            if (f.date() != null) {
                predicates.add(cb.equal(root.get("raceDate"), f.date()));
            }
            if (f.from() != null) {
                predicates.add(cb.greaterThanOrEqualTo(root.get("raceDate"), f.from()));
            }
            if (f.to() != null) {
                predicates.add(cb.lessThanOrEqualTo(root.get("raceDate"), f.to()));
            }
            if (!f.venue().isEmpty()) {
                predicates.add(cb.equal(root.get("venue"), f.venue()));
            }
            if (!f.status().isEmpty()) {
                predicates.add(cb.equal(root.get("status"), f.status()));
            }
            var kra = cb.equal(cb.substring(root.get("source"), 1, 4), "KRA_");
            var synthetic = cb.equal(root.get("source"), "synthetic_fixture");
            if ("KRA".equals(f.source())) {
                predicates.add(kra);
            } else if ("SYNTHETIC".equals(f.source())) {
                predicates.add(synthetic);
            } else if ("OTHER".equals(f.source())) {
                predicates.add(cb.and(cb.not(kra), cb.not(synthetic)));
            }
            return cb.and(predicates.toArray(Predicate[]::new));
        };
    }
}
