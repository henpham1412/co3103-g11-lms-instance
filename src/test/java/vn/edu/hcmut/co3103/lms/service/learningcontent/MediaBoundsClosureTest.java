package vn.edu.hcmut.co3103.lms.service.learningcontent;

import java.lang.management.ManagementFactory;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.api.condition.EnabledOnOs;
import org.junit.jupiter.api.condition.OS;
import org.springframework.http.HttpStatus;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.server.ResponseStatusException;
import vn.edu.hcmut.co3103.lms.entity.Material;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class MediaBoundsClosureTest {
    @TempDir Path scratch;

    @Test
    void oversizedVideoIsRejectedBeforeCopying() throws Exception {
        MultipartFile video = mock(MultipartFile.class);
        when(video.getSize()).thenReturn(200L * 1024 * 1024 + 1);
        var storage = new LocalMaterialStorageService(scratch);
        var failure = assertThrows(ResponseStatusException.class,
                () -> storage.store(video, Material.MaterialType.VIDEO));
        assertEquals(HttpStatus.CONTENT_TOO_LARGE, failure.getStatusCode());
        verify(video, never()).transferTo(any(Path.class));
        if ("true".equals(System.getenv("G11_VERIFY_CI_JVM_ARGS"))) {
            var args = ManagementFactory.getRuntimeMXBean().getInputArguments();
            assertTrue(args.contains("-Dg11.ci.originalJvmArgument=preserved"));
            assertTrue(args.contains("-Xmx768m"));
            assertTrue(args.contains("-XX:+UseG1GC"));
            System.out.println("Hosted Surefire JVM arguments verified");
        }
    }

    @Test
    @EnabledOnOs(OS.LINUX)
    void applicationStopsAnUnresponsiveProbeAtItsDeadline() throws Exception {
        Path stub = scratch.resolve("unresponsive-probe");
        Files.writeString(stub, "#!/bin/sh\nexec sleep 55\n");
        assertTrue(stub.toFile().setExecutable(true));
        Path input = Files.writeString(scratch.resolve("ordinary-input.mp4"), "placeholder");
        var validator = new MaterialContentValidator(stub.toString());
        long start = System.nanoTime();
        var failure = assertThrows(ResponseStatusException.class, () -> validator.videoType(input));
        Duration elapsed = Duration.ofNanos(System.nanoTime() - start);
        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE, failure.getStatusCode());
        assertTrue(elapsed.compareTo(Duration.ofSeconds(29)) >= 0, () -> "Exited too early: " + elapsed);
        assertTrue(elapsed.compareTo(Duration.ofSeconds(48)) < 0, () -> "Probe was not stopped: " + elapsed);
    }
}
