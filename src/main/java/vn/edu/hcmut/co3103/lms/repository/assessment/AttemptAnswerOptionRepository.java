package vn.edu.hcmut.co3103.lms.repository.assessment;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import vn.edu.hcmut.co3103.lms.entity.AttemptAnswerOption;
import vn.edu.hcmut.co3103.lms.entity.AttemptAnswerOptionId;

import java.util.List;
import java.util.UUID;

public interface AttemptAnswerOptionRepository extends JpaRepository<AttemptAnswerOption, AttemptAnswerOptionId> {
    List<AttemptAnswerOption> findByAnswer_Id(UUID answerId);

    interface Selection {
        UUID getAnswerId();
        UUID getOptionId();
    }

    @Query("""
            SELECT link.id.answerId AS answerId, link.id.optionId AS optionId
            FROM AttemptAnswerOption link WHERE link.id.answerId IN :answerIds
            ORDER BY link.id.answerId, link.id.optionId
            """)
    List<Selection> findSelectionsByAnswerIds(@Param("answerIds") List<UUID> answerIds);
}