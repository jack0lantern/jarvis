// @ts-check
const { test, expect } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const BASE_URL = "http://localhost:8080";
const APP_SECRET = process.env.APP_SECRET || "change-me-to-a-random-string";

// Read test inputs from file
const testInputs = fs
  .readFileSync(path.join(__dirname, "test_inputs.txt"), "utf-8")
  .split("\n")
  .filter((line) => line.trim());

test.describe("Jarvis E2E", () => {
  test("server is healthy", async ({ request }) => {
    const resp = await request.get(`${BASE_URL}/health`);
    expect(resp.ok()).toBeTruthy();
  });

  test("auth and connect", async ({ page }) => {
    await page.goto(BASE_URL);

    // Auth overlay should be visible
    await expect(page.locator("#auth-overlay")).toBeVisible();

    // Enter token and connect
    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");

    // Wait for connection - status badge should say Connected
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Auth overlay should be hidden
    await expect(page.locator("#auth-overlay")).toBeHidden();
  });

  test("remembered access token auto-connects after reload", async ({ page }) => {
    await page.goto(BASE_URL);
    await expect(page.locator("#auth-overlay")).toBeVisible();

    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    const stored = await page.evaluate(() =>
      localStorage.getItem("jarvis_access_token")
    );
    expect(stored).toBe(APP_SECRET);

    await page.reload();

    // Saved token skips the auth form; Daily join needs a user gesture, so voice gate appears once.
    await expect(page.locator("#auth-overlay")).toBeHidden({ timeout: 15000 });
    await expect(page.locator("#voice-gate")).toBeVisible({ timeout: 15000 });
    await page.click("#voice-gate-btn");
    await expect(page.locator("#voice-gate")).toBeHidden({ timeout: 15000 });
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });
  });

  test("send text and get bot response", async ({ page }) => {
    // Collect console logs for debugging
    const consoleLogs = [];
    page.on("console", (msg) => consoleLogs.push(`[${msg.type()}] ${msg.text()}`));

    await page.goto(BASE_URL);

    // Authenticate
    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait a moment for the pipeline to be ready (greeting may be in progress)
    await page.waitForTimeout(3000);

    // Send first test input
    const testMessage = testInputs[0]; // "hello"
    await page.fill("#text-input", testMessage);
    await page.click("#send-btn");

    // User message should appear in transcript
    await expect(
      page.locator("#messages .message.user").last()
    ).toContainText(testMessage, { timeout: 5000 });

    // Status should change to Processing
    await expect(page.locator("#status-bar")).toHaveText("Processing...", {
      timeout: 3000,
    });

    // Wait for bot response — either an assistant message appears or status changes
    // The bot_text app messages populate .message.assistant elements
    // The bot_speaking_end message resets status to "Ready"
    try {
      await expect(
        page.locator("#messages .message.assistant").last()
      ).toBeVisible({ timeout: 30000 });

      const botResponse = await page
        .locator("#messages .message.assistant")
        .last()
        .innerText();
      console.log("Bot responded:", botResponse);

      // Status should eventually return to Ready or Speaking
      await expect(page.locator("#status-bar")).not.toHaveText("Processing...", {
        timeout: 30000,
      });
    } catch (e) {
      // Dump debug info
      console.log("=== CONSOLE LOGS ===");
      consoleLogs.forEach((l) => console.log(l));
      console.log("=== STATUS BAR ===");
      console.log(await page.locator("#status-bar").innerText());
      console.log("=== MESSAGES ===");
      const msgs = await page.locator("#messages .message").allInnerTexts();
      console.log(msgs);
      throw e;
    }
  });

  test("send all test inputs and verify responses", async ({ page }) => {
    const consoleLogs = [];
    page.on("console", (msg) => consoleLogs.push(`[${msg.type()}] ${msg.text()}`));

    await page.goto(BASE_URL);

    // Authenticate
    await page.fill("#auth-token", APP_SECRET);
    await page.click("#auth-btn");
    await expect(page.locator("#connection-status")).toHaveText("Connected", {
      timeout: 15000,
    });

    // Wait for greeting
    await page.waitForTimeout(5000);

    for (const input of testInputs) {
      console.log(`\n--- Sending: "${input}" ---`);

      // Wait for Ready state before sending
      await expect(page.locator("#status-bar")).toHaveText(/Ready|Jarvis is speaking/, {
        timeout: 30000,
      });

      // If Jarvis is still speaking, wait for it to finish
      const statusText = await page.locator("#status-bar").innerText();
      if (statusText === "Jarvis is speaking") {
        await expect(page.locator("#status-bar")).toHaveText("Ready", {
          timeout: 30000,
        });
      }

      const assistantCountBefore = await page
        .locator("#messages .message.assistant")
        .count();

      // Send message
      await page.fill("#text-input", input);
      await page.click("#send-btn");

      // Wait for new assistant message
      try {
        await expect(
          page.locator("#messages .message.assistant")
        ).toHaveCount(assistantCountBefore + 1, { timeout: 30000 });

        // Wait for status to return to Ready (bot done speaking)
        await expect(page.locator("#status-bar")).toHaveText("Ready", {
          timeout: 30000,
        });

        const botReply = await page
          .locator("#messages .message.assistant")
          .last()
          .innerText();
        console.log(`Bot replied: ${botReply.substring(0, 100)}`);
      } catch (e) {
        console.log(`FAILED on input: "${input}"`);
        console.log("Status:", await page.locator("#status-bar").innerText());
        const msgs = await page.locator("#messages .message").allInnerTexts();
        console.log("All messages:", msgs);
        console.log("Console logs:", consoleLogs.slice(-10));
        throw e;
      }
    }
  });
});
