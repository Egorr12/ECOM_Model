import { describe, expect, it } from "vitest";

import { DEFAULT_DOS, dosColor, fmtBool, fmtDos, fmtInt, fmtNum } from "./format";

describe("форматы (ТЗ: штуки с разделителем тысяч, DOS с одним знаком, пустой DOS — «—»)", () => {
  it("штуки", () => {
    expect(fmtInt(326574)).toBe("326 574");
    expect(fmtInt(null)).toBe("—");
  });
  it("DOS", () => {
    expect(fmtDos(45.5)).toBe("45,5");
    expect(fmtDos(35)).toBe("35,0");
    expect(fmtDos(null)).toBe("—");
    expect(fmtDos(Number.NaN)).toBe("—");
  });
  it("спрос и да/нет", () => {
    expect(fmtNum(7177.01)).toBe("7 177,01");
    expect(fmtBool(true)).toBe("Да");
    expect(fmtBool(undefined)).toBe("—");
  });
  it("цвет DOS по порогам из настроек", () => {
    expect(dosColor(6.9, DEFAULT_DOS)).toBe("red");
    expect(dosColor(7, DEFAULT_DOS)).toBe("yellow");
    expect(dosColor(19.9, DEFAULT_DOS)).toBe("yellow");
    expect(dosColor(20, DEFAULT_DOS)).toBeUndefined();
    expect(dosColor(90.1, DEFAULT_DOS)).toBe("blue");
    expect(dosColor(null, DEFAULT_DOS)).toBeUndefined();
    expect(dosColor(50, { red: 60, yellow: 70, blue: 100 })).toBe("red");
  });
});
