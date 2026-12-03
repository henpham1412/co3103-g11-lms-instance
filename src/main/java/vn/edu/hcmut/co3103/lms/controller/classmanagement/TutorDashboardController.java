package vn.edu.hcmut.co3103.lms.controller.classmanagement;

import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import vn.edu.hcmut.co3103.lms.repository.classmanagement.TutorDashboardRepository;

import java.util.UUID;

@RestController
public class TutorDashboardController {
    private final TutorDashboardRepository dashboard;

    public TutorDashboardController(TutorDashboardRepository dashboard) {
        this.dashboard = dashboard;
    }

    @GetMapping("/api/v1/tutor/dashboard/summary")
    @PreAuthorize("hasRole('TUTOR')")
    public TutorDashboardRepository.Summary summary(@AuthenticationPrincipal Jwt jwt) {
        return dashboard.summarize(UUID.fromString(jwt.getSubject()));
    }
}
