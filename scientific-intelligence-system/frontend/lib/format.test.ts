import { describe, expect, it } from "vitest";

import {
  authorLine,
  detectIdentifier,
  fullTextLabel,
  locationParts,
  plainDetail,
  progressLabel,
  publicationLabel,
  quoted,
} from "./format";

describe("detectIdentifier", () => {
  it("recognises the three kinds", () => {
    expect(detectIdentifier(" 10.1038/nbt.2958 ")).toEqual({ doi: "10.1038/nbt.2958" });
    expect(detectIdentifier("https://doi.org/10.1038/NBT.2958")).toEqual({
      doi: "10.1038/NBT.2958",
    });
    expect(detectIdentifier("25093879")).toEqual({ pmid: "25093879" });
    expect(detectIdentifier("PMID: 25093879")).toEqual({ pmid: "25093879" });
    expect(detectIdentifier("pmc13802926")).toEqual({ pmcid: "PMC13802926" });
  });

  it("returns null for anything else instead of guessing", () => {
    for (const input of ["", "   ", "bioprinting review", "PMC", "12ab", "doi.org/nothing"]) {
      expect(detectIdentifier(input)).toBeNull();
    }
  });
});

describe("labels", () => {
  it("names publication types without overstating peer review", () => {
    expect(publicationLabel("peer_reviewed")).toBe("Journal article");
    expect(publicationLabel("preprint")).toBe("Preprint");
    expect(publicationLabel("retracted")).toBe("Retracted");
    expect(publicationLabel("unknown")).toBe("Type not established");
  });

  it("names every full-text outcome", () => {
    expect(fullTextLabel("ingested")).toBe("Full text ingested");
    expect(fullTextLabel("already_ingested")).toBe("Full text already stored");
    expect(fullTextLabel("refused")).toBe("No open-access full text");
    expect(fullTextLabel("source_unavailable")).toBe("Europe PMC unavailable");
    expect(fullTextLabel("not_attempted")).toBe("Full text not attempted");
    expect(fullTextLabel("failed")).toBe("Full text unusable");
    expect(fullTextLabel("not_from_this_run")).toBe("Already in the library");
  });
});

describe("plainDetail and quoted", () => {
  it("removes only a leading reason code", () => {
    expect(plainDetail("licence_not_open: The licence (none stated) is not open."))
      .toBe("The licence (none stated) is not open.");
    expect(plainDetail("PMC42, licence cc by")).toBe("PMC42, licence cc by");
    expect(plainDetail("Note: kept")).toBe("Note: kept");
  });

  it("quotes a title without doubling the full stop", () => {
    expect(quoted("A review.")).toBe("“A review”");
    expect(quoted("Inks v2.0")).toBe("“Inks v2.0”");
  });
});

describe("progressLabel", () => {
  it("describes each stage and counts from one", () => {
    expect(progressLabel("queued", 0, 0)).toMatch(/Waiting/);
    expect(progressLabel("searching", 0, 3)).toBe("Searching the sources (1 of 3)");
    expect(progressLabel("ingesting", 2, 5)).toBe("Fetching open-access full text (work 3 of 5)");
    expect(progressLabel("retrieving", 0, 1)).toMatch(/passages/);
    expect(progressLabel("something new", 0, 0)).toBe("Working");
  });
});

describe("authorLine", () => {
  it("shortens long author lists and says how many were left out", () => {
    expect(authorLine(["A", "B"], 2014)).toBe("A, B (2014)");
    expect(authorLine(["A", "B", "C", "D", "E"], null)).toBe("A, B, C and 2 more");
    expect(authorLine([], 2020)).toBe("No authors in the record (2020)");
  });
});

describe("locationParts", () => {
  it("splits a fragment location into its section path and its place", () => {
    expect(locationParts("2. Methods > 2.1. Inks > paragraph 3")).toEqual({
      path: ["2. Methods", "2.1. Inks"],
      place: "paragraph 3",
    });
    expect(locationParts("Abstract")).toEqual({ path: [], place: "Abstract" });
  });
});
