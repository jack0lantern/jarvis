// @ts-check
const { test, expect } = require("@playwright/test");

const BASE_URL = "http://localhost:8080";
const APP_SECRET = process.env.APP_SECRET || "change-me-to-a-random-string";

test.describe("Stop Command E2E", () => {
  test("text 'stop' interrupts bot while speaking", async ({ page }) => {
    const consoleLogs = [];
    page.on("console", (msg) => consoleLogs.push(`[${msg.type()}] ${msg.text()}`));

    await page.goto(BASE_URL);

    // Authenticate
    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait for greeting to start speaking
    await expect(page.locator("#status-bar")).toHaveText("Jarvis is speaking", {
      timeout: 15000,
    });

    // While Jarvis is speaking, send "stop" via text input
    await page.fill("#text-input", "stop");
    await page.click("#send-btn");

    // Client should immediately reset to Ready (stop is handled client-side + server-side)
    await expect(page.locator("#status-bar")).toHaveText("Ready", {
      timeout: 5000,
    });

    console.log("Stop command successfully interrupted the bot");
  });

  test("text 'enough' interrupts bot while speaking", async ({ page }) => {
    await page.goto(BASE_URL);

    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait for greeting
    await expect(page.locator("#status-bar")).toHaveText("Jarvis is speaking", {
      timeout: 15000,
    });

    // Send "enough" — should match expanded stop patterns
    await page.fill("#text-input", "enough");
    await page.click("#send-btn");

    await expect(page.locator("#status-bar")).toHaveText("Ready", {
      timeout: 5000,
    });

    console.log("'enough' successfully interrupted the bot");
  });

  test("text 'never mind' interrupts bot while speaking", async ({ page }) => {
    await page.goto(BASE_URL);

    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait for greeting
    await expect(page.locator("#status-bar")).toHaveText("Jarvis is speaking", {
      timeout: 15000,
    });

    // Send "never mind"
    await page.fill("#text-input", "never mind");
    await page.click("#send-btn");

    await expect(page.locator("#status-bar")).toHaveText("Ready", {
      timeout: 5000,
    });

    console.log("'never mind' successfully interrupted the bot");
  });

  test("non-stop text goes to Processing (not instant Ready)", async ({ page }) => {
    await page.goto(BASE_URL);

    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait for greeting to start, then stop it so we have a clean state
    await expect(page.locator("#status-bar")).toHaveText("Jarvis is speaking", {
      timeout: 15000,
    });
    await page.fill("#text-input", "stop");
    await page.click("#send-btn");
    await expect(page.locator("#status-bar")).toHaveText("Ready", {
      timeout: 5000,
    });

    // Now send a normal question
    await page.fill("#text-input", "what time is it?");
    await page.click("#send-btn");

    // Should go to Processing (not immediately back to Ready like stop would)
    await expect(page.locator("#status-bar")).toHaveText("Processing...", {
      timeout: 5000,
    });

    // User message should appear in transcript
    await expect(
      page.locator("#messages .message.user").last()
    ).toContainText("what time is it?", { timeout: 5000 });

    console.log("Normal text correctly went to LLM for processing");
  });
});
