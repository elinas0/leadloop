import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

// Vitest runs without global test functions here, so Testing Library
// cannot clean up by itself. Remove each rendered page after its test.
afterEach(() => {
  cleanup();
});
