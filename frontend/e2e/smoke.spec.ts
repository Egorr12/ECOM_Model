import { expect, test } from "@playwright/test";

// Сценарий ТЗ: открыть Пульт → FBS → ввести количество → утвердить → получить файл для кабинета.
test("Пульт → FBS → ввод количества → утверждение → файл", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Логин").fill("e2e");
  await page.getByLabel("Пароль").fill(process.env.E2E_PASSWORD ?? "e2e-password-1");
  await page.getByRole("button", { name: "Войти" }).click();

  // Пульт: контрольные цифры ТЗ видны на карточке Ozon · FBO
  await expect(page.getByText("Канал × статус")).toBeVisible();
  const ozon = page.locator(".mantine-Card-root", { hasText: "Ozon · FBO" }).first();
  await expect(ozon).toContainText("326 574");
  await expect(ozon).toContainText("61 806");

  // FBS: очередь по умолчанию — «Закончился, есть на ЦС»
  await page.getByRole("link", { name: "FBS" }).click();
  await expect(page.getByText("Очередь FBS")).toBeVisible();
  await expect(page.getByText("687 строк")).toBeVisible();
  const first = page.locator('[data-fbs-input="0"]');
  await first.fill("12");
  await first.press("Enter");
  await expect(page.locator('[data-fbs-input="1"]')).toBeFocused();
  await page.locator('[data-fbs-input="1"]').fill("6");

  // живая проверка по ЦС и утверждение по площадке
  const approve = page.getByRole("button", { name: /Утвердить Ozon: 2 SKU, 18 шт/ });
  await expect(approve).toBeVisible();
  await approve.click();
  await expect(page.getByText("Утверждено")).toBeVisible();

  // решения видны на экране «Решения и выгрузки»
  await page.getByRole("link", { name: "Решения и выгрузки" }).click();
  await expect(page.getByRole("cell", { name: "утверждено" }).first()).toBeVisible();

  // файл для кабинета Ozon FBS по утверждённым решениям
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: /Ozon FBS\s*2 SKU/ }).click();
  const file = await downloading;
  expect(file.suggestedFilename()).toMatch(/^Ozon_FBS_.*\.xlsx$/);
  await expect(page.getByRole("cell", { name: "выгружено" }).first()).toBeVisible();
  await expect(page.getByText("ждёт загрузки в кабинет")).toBeVisible();
  await page.getByRole("button", { name: "Загружено в кабинет" }).click();
  await expect(page.getByText("ждёт следующего снапшота")).toBeVisible();
});

test("карточка SKU открывается из поиска (Ctrl+K)", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Логин").fill("e2e");
  await page.getByLabel("Пароль").fill(process.env.E2E_PASSWORD ?? "e2e-password-1");
  await page.getByRole("button", { name: "Войти" }).click();
  await expect(page.getByText("Канал × статус")).toBeVisible();
  await page.keyboard.press("Control+k");
  await page.getByPlaceholder("Артикул или часть названия").fill("M561311");
  await page.getByPlaceholder("Артикул или часть названия").press("Enter");
  await expect(page.getByText('MP МАСКА ДЛЯ ВОЛОС "LOCO-LOCO" ПИТАНИЕ И УВЛАЖНЕНИЕ, 200 мл')).toBeVisible();
  await expect(page.getByText("2. ЦС не хватает").first()).toBeVisible();
});
