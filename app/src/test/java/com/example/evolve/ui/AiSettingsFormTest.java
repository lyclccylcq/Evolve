package com.example.evolve.ui;

import com.example.evolve.data.Models;
import org.junit.Test;
import static org.junit.Assert.*;

public class AiSettingsFormTest {
    @Test public void deepSeekExampleCannotTransferAnExistingProviderKey() {
        Models.AiConfigRequest form = AiSettingsForm.deepSeekExample();
        assertEquals("https://api.deepseek.com/", form.baseUrl);
        assertEquals("chat_completions", form.protocol);
        assertEquals("deepseek-flash", form.model);
        assertNull(form.apiKey);
        assertFalse(form.vision);
        assertNotNull(AiSettingsForm.error(form.baseUrl, form.model, "", true, "https://example.org/"));
        assertNull(AiSettingsForm.error(form.baseUrl, form.model, "", true, "https://api.deepseek.com"));
    }

    @Test public void apiRootNormalizesHttpsHostPortAndTrailingSlash() {
        assertEquals("https://api.example.com/v1/", AiSettingsForm.endpoint("https://API.EXAMPLE.COM:443/v1"));
        assertEquals("https://api.example.com/", AiSettingsForm.endpoint("https://api.example.com"));
    }
    @Test public void fullOperationsAndEmbeddedCredentialsAreNotAcceptedAsRoots() {
        for (String url : new String[]{"http://api.example.com", "https://user:synthetic@api.example.com", "https://api.example.com?key=synthetic", "https://api.example.com/#secret", "https://api.example.com/v1/responses", "https://api.example.com/v1/chat/completions", "https://api.example.com/v1/../admin"}) {
            assertNull(url, AiSettingsForm.endpoint(url));
        }
    }
    @Test public void newConfigurationRequiresPersonalKeyAndModel() {
        assertNotNull(AiSettingsForm.error("https://api.example.com/v1/", "model", "", false, null));
        assertNotNull(AiSettingsForm.error("https://api.example.com/v1/", "", "synthetic-key", false, null));
    }
    @Test public void retainingSavedKeyRequiresTheSameNormalizedEndpoint() {
        assertNull(AiSettingsForm.error("https://api.example.com/v1", "new-model", "", true, "https://api.example.com/v1/"));
        assertNotNull(AiSettingsForm.error("https://another.example.com/v1", "model", "", true, "https://api.example.com/v1/"));
        assertNotNull(AiSettingsForm.error("https://api.example.com/other", "model", "", true, "https://api.example.com/v1/"));
    }
    @Test public void explicitNewKeyAllowsSwitchingEndpointAndProtocol() {
        assertNull(AiSettingsForm.error("https://another.example.com/v1/", "model", "synthetic-new-key", true, "https://api.example.com/v1/"));
        Models.AiConfigRequest request = AiSettingsForm.request("https://another.example.com/v1", " model ", " synthetic-new-key ", true, true);
        assertEquals("chat_completions", request.protocol); assertEquals("model", request.model); assertTrue(request.vision);
    }
    @Test public void blankKeyIsOmittedFromTransientUpdateRequest() {
        Models.AiConfigRequest request = AiSettingsForm.request("https://api.example.com/v1", "model", " ", false, false);
        assertNull(request.apiKey); assertEquals("responses", request.protocol);
    }
    @Test public void malformedKeyCannotBeSubmitted() {
        assertNotNull(AiSettingsForm.error("https://api.example.com/v1", "model", "synthetic key", false, null));
    }
}
