import { test } from "node:test";
import assert from "node:assert/strict";
import { getApiErrorMessage, getBlobApiErrorMessage } from "../src/api/errorMessage.ts";

const errorWithData = (data) => ({ isAxiosError: true, response: { data } });
const fallback = "Please try again.";

test("reads direct and wrapped detail messages", () => {
  assert.equal(getApiErrorMessage(errorWithData({ detail: "Not allowed." }), fallback), "Not allowed.");
  assert.equal(getApiErrorMessage(errorWithData({ errors: { detail: "Not allowed." } }), fallback), "Not allowed.");
});

test("formats field errors and nested validation messages", () => {
  const error = errorWithData({ errors: {
    email: ["Invalid address."],
    password: ["Too short.", "Too common."],
    non_field_errors: ["Check your details."],
  } });
  assert.equal(getApiErrorMessage(error, fallback),
    "email: Invalid address. | password: Too short., Too common. | Check your details.");
});

test("falls back for missing or unrecognizable errors", () => {
  assert.equal(getApiErrorMessage(new Error("network"), fallback), fallback);
  assert.equal(getApiErrorMessage(errorWithData({ errors: {} }), fallback), fallback);
});

test("reads errors from blob responses and handles invalid JSON", async () => {
  const json = new Blob([JSON.stringify({ errors: { detail: "Download denied." } })]);
  assert.equal(await getBlobApiErrorMessage(errorWithData(json), fallback), "Download denied.");
  assert.equal(await getBlobApiErrorMessage(errorWithData(new Blob(["not JSON"])), fallback), fallback);
});
