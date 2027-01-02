package dev.keiba.catalog;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import dev.keiba.common.ApiException;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.domain.Specification;

class RaceSearchServiceTest {

    private final RaceRepository races = mock(RaceRepository.class);
    private final CatalogService catalog = mock(CatalogService.class);
    private final Clock clock = Clock.fixed(Instant.parse("2027-01-01T15:01:00Z"), ZoneOffset.UTC);
    private final RaceSearchService service = new RaceSearchService(races, catalog, clock);

    @Test
    void homeUsesKoreanDayAcrossUtcMidnightAndCapsEachSection() {
        when(races.findAll(any(Specification.class), any(Pageable.class))).thenReturn(new PageImpl<>(List.of()));
        when(races.count()).thenReturn(8L);
        var home = service.home();
        assertEquals(LocalDate.of(2027, 1, 2), home.asOfDate());
        assertEquals("Asia/Seoul", home.timeZone());
        assertEquals(8, home.totalRaces());
        verify(races, times(2)).findAll(any(Specification.class), argThat((Pageable p) -> p.getPageSize() == 3));
    }

    @Test
    void invalidFiltersAreRejectedBeforeQuerying() {
        var base = new RaceSearchService.Filters("", null, null, null, "", "", "");
        for (Runnable call : new Runnable[] {
            () -> service.search(base, -1, "desc"),
            () -> service.search(base, 0, "sideways"),
            () -> service.search(new RaceSearchService.Filters("", null, null, null, "", "UNKNOWN", ""), 0, "desc"),
            () -> service.search(new RaceSearchService.Filters("", null, null, null, "", "", "UNKNOWN"), 0, "desc"),
            () ->
                service.search(
                    new RaceSearchService.Filters(
                        "",
                        null,
                        LocalDate.of(2027, 2, 1),
                        LocalDate.of(2027, 1, 1),
                        "",
                        "",
                        ""
                    ),
                    0,
                    "desc"
                )
        }) {
            assertEquals(400, assertThrows(ApiException.class, call::run).status());
        }
        verifyNoInteractions(races);
    }
}
