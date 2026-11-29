"""CLI entry point for the owned football historical archive import."""
import os
from datetime import datetime, timezone

from football_archive import sync_football_archive
from football_open_data_archive import sync_openfootball_archive
from football_open_matchday_archive import sync_open_matchday_archive


def resolve_year_range(start_year=None, end_year=None, current_year=None):
    """Use the current and previous season by default; honor explicit manual ranges."""
    year = int(current_year or datetime.now(timezone.utc).year)
    end = int(end_year) if str(end_year or "").strip() else year
    start = (
        int(start_year)
        if str(start_year or "").strip()
        else max(2000, end - 1 if str(end_year or "").strip() else year - 1)
    )
    return start, end


def build_sync_markdown_summary(combined):
    """Build a readable per-source/per-competition report for GitHub Actions."""
    lines = [
        "# Football archive synchronization",
        "",
        f"**Overall result:** {'SUCCESS' if combined.get('success') else 'FAILED'}",
        "",
        "| Source | Competition | Season | Status | Matches processed | Latest result |",
        "|---|---|---:|---|---:|---|",
    ]
    warnings = []
    for source in combined.get("sources", []):
        source_name = source.get("source", "unknown")
        for item in source.get("season_results", []):
            status = item.get("status", "unknown")
            if status == "available" and int(item.get("matches", 0)) == 0:
                label = "Available, zero matches"
                warnings.append(
                    f"{source_name} / {item.get('competition')} / {item.get('season')}: "
                    "the source file exists but contains no completed matches."
                )
            elif status == "unavailable":
                label = "Not published / unavailable (404)"
                warnings.append(
                    f"{source_name} / {item.get('competition')} / {item.get('season')}: "
                    "the source file is not available (404); this is reported, not treated as a download error."
                )
            elif status == "failed":
                label = "FAILED"
            else:
                label = "Available"
            lines.append(
                f"| {source_name} | {item.get('competition', '-')} | "
                f"{item.get('season', '-')} | {label} | {int(item.get('matches', 0))} | "
                f"{item.get('latest_match_date') or '-'} |"
            )

        lines.extend([
            "",
            f"**{source_name}:** {int(source.get('downloaded', 0))} matches downloaded; "
            f"{int(source.get('inserted_or_updated', 0))} rows submitted to Supabase upsert; "
            f"{int(source.get('failed_files', 0))} failed files; "
            f"{int(source.get('unavailable_files', 0))} unavailable files.",
        ])

        if source.get("attribution"):
            lines.append(
                f"**Attribution:** {source['attribution']} — {source.get('source_url', '')}"
            )
        for coverage in source.get("coverage_by_competition", []):
            if coverage.get("latest_match_date"):
                lines.append(
                    f"**Latest result — {coverage.get('competition')}: "
                    f"{coverage['latest_match_date']}**"
                )

    lines.extend(["", "## Warnings and errors"])
    if warnings:
        lines.extend(f"- {warning}" for warning in warnings)
    else:
        lines.append("- No unavailable or empty source files reported.")

    errors = [
        error
        for source in combined.get("sources", [])
        for error in source.get("errors", [])
    ]
    if errors:
        lines.extend(f"- Import error: {error}" for error in errors)
    if not combined.get("success"):
        lines.append("- One or more source imports failed. Review the workflow logs before considering the archive current.")
    lines.append("")
    return "\n".join(lines)


def write_github_step_summary(combined, summary_path=None):
    """Append the sync report to GitHub Actions when the runner provides a summary path."""
    path = summary_path or os.getenv("GITHUB_STEP_SUMMARY")
    if not path:
        return False
    with open(path, "a", encoding="utf-8") as summary_file:
        summary_file.write(build_sync_markdown_summary(combined))
    return True


if __name__ == "__main__":
    start_year, end_year = resolve_year_range(
        os.getenv("FOOTBALL_ARCHIVE_START_YEAR"),
        os.getenv("FOOTBALL_ARCHIVE_END_YEAR"),
    )
    football_data_result = sync_football_archive(start_year=start_year, end_year=end_year)
    openfootball_result = sync_openfootball_archive(start_year=start_year, end_year=end_year)
    open_matchday_result = sync_open_matchday_archive(start_year=start_year, end_year=end_year)
    combined = {
        "success": (
            football_data_result["success"]
            and openfootball_result["success"]
            and open_matchday_result["success"]
        ),
        "sources": [football_data_result, openfootball_result, open_matchday_result],
    }
    print(combined)
    write_github_step_summary(combined)
    if not combined["success"]:
        raise SystemExit(1)
