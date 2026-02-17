#!/usr/bin/env python3
"""Import Bing AI grounding queries from CSV export.

Reads CSV files matching data/imports/bing-ai-*.csv, parses grounding_query,
url, impressions, and clicks columns. Identifies AI citation gaps where
queries have no clicks or low CTR, indicating the site was grounded but
users did not click through.

Output: data/snapshots/bing-ai-{date}.json
"""

import argparse
import csv
import glob
import json
import sys
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.lib.config import SiteConfig
from scripts.platforms import get_adapter


LOW_CTR_THRESHOLD = 0.02
MIN_IMPRESSIONS_FOR_GAP = 5


def find_import_files(imports_dir):
    """Find all Bing AI CSV files in the imports directory."""
    pattern = str(imports_dir / "bing-ai-*.csv")
    files = sorted(glob.glob(pattern), reverse=True)
    return files


def parse_csv_file(filepath):
    """Parse a Bing AI grounding CSV file into structured rows."""
    rows = []
    expected_columns = {"grounding_query", "url", "impressions", "clicks"}

    try:
        with open(filepath, "r", encoding="utf-8-sig") as f:
            # Detect delimiter (comma or tab)
            sample = f.read(2048)
            f.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
            reader = csv.DictReader(f, dialect=dialect)

            # Normalize header names (lowercase, strip whitespace, replace spaces)
            if reader.fieldnames:
                field_map = {}
                for field in reader.fieldnames:
                    normalized = field.strip().lower().replace(" ", "_").replace("-", "_")
                    field_map[normalized] = field

                # Verify required columns exist
                normalized_fields = set(field_map.keys())
                missing = expected_columns - normalized_fields
                if missing:
                    # Try alternative column names
                    alt_names = {
                        "grounding_query": ["query", "search_query", "grounding_term"],
                        "url": ["page", "page_url", "landing_page"],
                        "impressions": ["imps", "impression_count"],
                        "clicks": ["click_count", "total_clicks"],
                    }
                    for req_col in list(missing):
                        for alt in alt_names.get(req_col, []):
                            if alt in normalized_fields:
                                field_map[req_col] = field_map[alt]
                                missing.discard(req_col)
                                break

                if missing:
                    print(f"  WARNING: Missing columns in {filepath}: {missing}")
                    print(f"  Available columns: {list(field_map.keys())}")
                    return rows

                # Re-read with corrected mapping
                f.seek(0)
                reader = csv.DictReader(f, dialect=dialect)

                for line_num, row in enumerate(reader, start=2):
                    try:
                        grounding_query = row.get(
                            field_map.get("grounding_query", ""), ""
                        ).strip()
                        url = row.get(field_map.get("url", ""), "").strip()
                        impressions_raw = row.get(
                            field_map.get("impressions", ""), "0"
                        ).strip()
                        clicks_raw = row.get(
                            field_map.get("clicks", ""), "0"
                        ).strip()

                        # Parse numeric fields
                        impressions = int(
                            impressions_raw.replace(",", "")
                        ) if impressions_raw else 0
                        clicks = int(
                            clicks_raw.replace(",", "")
                        ) if clicks_raw else 0

                        if not grounding_query:
                            continue

                        ctr = round(clicks / impressions, 4) if impressions > 0 else 0.0

                        rows.append({
                            "grounding_query": grounding_query,
                            "url": url,
                            "impressions": impressions,
                            "clicks": clicks,
                            "ctr": ctr,
                            "source_file": Path(filepath).name,
                            "source_line": line_num,
                        })
                    except (ValueError, TypeError) as e:
                        print(f"  WARNING: Skipping line {line_num} in {filepath}: {e}")
                        continue

    except FileNotFoundError:
        print(f"ERROR: File not found: {filepath}")
    except Exception as e:
        print(f"ERROR: Failed to parse {filepath}: {e}")

    return rows


def identify_citation_gaps(rows):
    """Identify queries where the site is grounded but not clicked."""
    gaps = {
        "no_clicks": [],
        "low_ctr": [],
        "no_url": [],
    }

    for row in rows:
        impressions = row["impressions"]
        clicks = row["clicks"]
        ctr = row["ctr"]
        url = row["url"]

        # No URL associated - query grounded but site not cited with a link
        if not url and impressions >= MIN_IMPRESSIONS_FOR_GAP:
            gaps["no_url"].append({
                **row,
                "gap_type": "no_url",
                "gap_reason": "Query grounded but no URL citation provided",
            })
            continue

        # Zero clicks with meaningful impressions
        if clicks == 0 and impressions >= MIN_IMPRESSIONS_FOR_GAP:
            gaps["no_clicks"].append({
                **row,
                "gap_type": "no_clicks",
                "gap_reason": "Grounded with impressions but zero clicks",
            })
            continue

        # Low CTR with meaningful impressions
        if ctr < LOW_CTR_THRESHOLD and impressions >= MIN_IMPRESSIONS_FOR_GAP:
            gaps["low_ctr"].append({
                **row,
                "gap_type": "low_ctr",
                "gap_reason": f"CTR ({ctr:.2%}) below threshold ({LOW_CTR_THRESHOLD:.2%})",
            })

    return gaps


def compute_import_summary(rows, gaps):
    """Compute summary statistics for the import."""
    total_impressions = sum(r["impressions"] for r in rows)
    total_clicks = sum(r["clicks"] for r in rows)
    unique_queries = len(set(r["grounding_query"] for r in rows))
    unique_urls = len(set(r["url"] for r in rows if r["url"]))

    total_gap_queries = sum(len(v) for v in gaps.values())

    return {
        "total_rows": len(rows),
        "unique_queries": unique_queries,
        "unique_urls": unique_urls,
        "total_impressions": total_impressions,
        "total_clicks": total_clicks,
        "overall_ctr": round(total_clicks / total_impressions, 4) if total_impressions > 0 else 0.0,
        "gap_counts": {k: len(v) for k, v in gaps.items()},
        "total_gap_queries": total_gap_queries,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Import Bing AI grounding queries from CSV"
    )
    parser.add_argument(
        "--config", default=None,
        help="Path to site config file (default: auto-detect)"
    )
    parser.add_argument(
        "--file", default=None,
        help="Specific CSV file to import (default: latest bing-ai-*.csv)"
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Import all bing-ai-*.csv files, not just the latest"
    )
    args = parser.parse_args()

    # Load site configuration
    try:
        config = SiteConfig(args.config) if args.config else SiteConfig()
    except Exception as e:
        print(f"ERROR: Failed to load site config: {e}")
        sys.exit(1)

    today = date.today()
    imports_dir = PROJECT_ROOT / "data" / "imports"

    # Find CSV files to import
    if args.file:
        csv_files = [args.file]
        print(f"Importing specified file: {args.file}")
    else:
        csv_files = find_import_files(imports_dir)
        if not csv_files:
            print(f"ERROR: No bing-ai-*.csv files found in {imports_dir}")
            sys.exit(1)

        if not args.all:
            csv_files = csv_files[:1]  # Latest only

        print(f"Found {len(csv_files)} CSV file(s) to import.")

    # Parse all CSV files
    all_rows = []
    for csv_file in csv_files:
        print(f"Parsing: {csv_file}")
        rows = parse_csv_file(csv_file)
        print(f"  Parsed {len(rows)} rows.")
        all_rows.extend(rows)

    if not all_rows:
        print("ERROR: No valid data rows found in any CSV file.")
        sys.exit(1)

    print(f"Total rows across all files: {len(all_rows)}")

    # Identify citation gaps
    print("Identifying AI citation gaps...")
    gaps = identify_citation_gaps(all_rows)
    for gap_type, gap_rows in gaps.items():
        print(f"  {gap_type}: {len(gap_rows)} queries")

    # Compute summary
    summary = compute_import_summary(all_rows, gaps)
    print(f"Summary: {summary['unique_queries']} unique queries, "
          f"{summary['total_gap_queries']} gap queries")

    # Assemble output
    output = {
        "metadata": {
            "imported_at": today.isoformat(),
            "source_files": [str(f) for f in csv_files],
            "summary": summary,
        },
        "grounding_queries": all_rows,
        "citation_gaps": gaps,
    }

    # Save to data/snapshots/
    output_dir = PROJECT_ROOT / "data" / "snapshots"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"bing-ai-{today.isoformat()}.json"

    try:
        with open(output_file, "w") as f:
            json.dump(output, f, indent=2, default=str)
        print(f"Saved: {output_file}")
    except Exception as e:
        print(f"ERROR: Failed to save output: {e}")
        sys.exit(1)

    print("Bing AI import complete.")


if __name__ == "__main__":
    main()
