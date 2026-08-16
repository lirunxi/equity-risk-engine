import { describe, expect, it } from "vitest";

import { ApiFailure } from "./api";
import { failureIssue } from "./errorPresentation";

describe("provider failure presentation", () => {
  it.each([
    [
      "PROVIDER_AUTHENTICATION_FAILED",
      "CHECK_PROVIDER_TOKEN",
      "provider.tiingo_metadata",
      "Tiingo authentication and listing metadata: Tiingo rejected the configured credential.",
    ],
    [
      "PROVIDER_RATE_LIMITED",
      "RETRY_AFTER_PROVIDER_WINDOW",
      "provider.openfigi_mapping",
      "OpenFIGI listing mapping: The provider rate limit was reached.",
    ],
    [
      "PROVIDER_NETWORK_UNAVAILABLE",
      "CHECK_NETWORK_AND_RETRY",
      "provider.openfigi_mapping",
      "OpenFIGI listing mapping: The provider could not be reached over the network.",
    ],
    [
      "PROVIDER_TLS_FAILED",
      "VERIFY_SYSTEM_TIME_AND_TRUST_STORE",
      "provider.tiingo_catalog",
      "Tiingo ticker catalog: A secure provider connection could not be verified.",
    ],
    [
      "PROVIDER_UNAVAILABLE",
      "RETRY_LATER_OR_CONTACT_PROVIDER",
      "provider.tiingo_metadata",
      "Tiingo authentication and listing metadata: The provider is temporarily unavailable.",
    ],
    [
      "PROVIDER_RESPONSE_INVALID",
      "CHECK_FOR_APPLICATION_UPDATE",
      "provider.tiingo_catalog",
      "Tiingo ticker catalog: The provider returned an unsupported or changed response.",
    ],
  ])("identifies %s without exposing provider internals", (code, remediation, field, message) => {
    const issue = failureIssue(
      new ApiFailure(503, {
        schema_version: "LOCAL_API_ERROR_V1",
        error_code: code,
        remediation_code: remediation,
        field,
        retryable: code === "PROVIDER_RATE_LIMITED",
      }),
    );

    expect(issue.field).toBe(field);
    expect(issue.code).toBe(`${code} · ${remediation}`);
    expect(issue.message).toContain(message);
  });
});
