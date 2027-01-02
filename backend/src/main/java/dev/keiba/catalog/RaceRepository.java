package dev.keiba.catalog;

import java.time.LocalDate;
import org.springframework.data.domain.*;
import org.springframework.data.jpa.repository.*;

public interface RaceRepository extends JpaRepository<Race, Long>, JpaSpecificationExecutor<Race> {
    @Query("select distinct r.venue from Race r order by r.venue")
    java.util.List<String> venues();

    @Query(
        "select r from Race r where r.status='SCHEDULED' and r.raceDate between :today and :through and exists (select f.id from RaceFavorite f where f.member.id=:user and f.race=r) and not exists (select e.id from Entry e where e.race=r and e.finishPosition is not null)"
    )
    java.util.List<Race> upcomingSaved(Long user, LocalDate today, LocalDate through);
}
