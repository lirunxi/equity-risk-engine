import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  document.head.innerHTML =
    '<meta name="equity-risk-csrf" content="synthetic-m2-008-csrf-value-0001">';
  localStorage.clear();
  sessionStorage.clear();
});

afterEach(() => {
  cleanup();
});
