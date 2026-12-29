#!/usr/bin/env bash
# Apply the repository settings that GitHub does not read from files. Needs `gh` with admin rights;
# run it once after the first push to main, and again whenever the settings below change.
set -euo pipefail
REPO=${1:-maximiliancw/zeroAiD}

echo "Topics for discovery; wiki and projects off so issues and the docs stay the only entry points"
gh repo edit "$REPO" --enable-wiki=false --enable-projects=false \
    --add-topic 0ad --add-topic rts --add-topic game-advisor --add-topic llm --add-topic python \
    --add-topic voice-assistant --add-topic speech-to-text --add-topic text-to-speech

echo "Merging: squash only, auto-merge on, merged branches removed"
gh api --silent -X PATCH "repos/$REPO" -F allow_auto_merge=true -F delete_branch_on_merge=true \
    -F allow_squash_merge=true -F allow_merge_commit=false -F allow_rebase_merge=false \
    -F 'security_and_analysis[secret_scanning][status]=enabled' \
    -F 'security_and_analysis[secret_scanning_push_protection][status]=enabled'

echo "Security: private reports, Dependabot alerts and fixes, CodeQL"
gh api --silent -X PUT "repos/$REPO/private-vulnerability-reporting"
gh api --silent -X PUT "repos/$REPO/vulnerability-alerts"
gh api --silent -X PUT "repos/$REPO/automated-security-fixes"
gh api --silent -X PATCH "repos/$REPO/code-scanning/default-setup" -f state=configured \
    -f 'languages[]=actions' -f 'languages[]=python' -f 'languages[]=javascript-typescript'

echo "Actions: read-only token, pinned actions, approval for outside contributors"
gh api --silent -X PUT "repos/$REPO/actions/permissions" \
    -F enabled=true -f allowed_actions=all -F sha_pinning_required=true
gh api --silent -X PUT "repos/$REPO/actions/permissions/workflow" \
    -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false
gh api --silent -X PUT "repos/$REPO/actions/permissions/fork-pr-contributor-approval" \
    -f approval_policy=all_external_contributors

echo "Pages: deployed by the Documentation workflow"
gh api --silent -X POST "repos/$REPO/pages" -f build_type=workflow ||
    gh api --silent -X PUT "repos/$REPO/pages" -f build_type=workflow

echo "Environment pypi: the maintainer approves each release, only v* tags may deploy"
gh api --silent -X PUT "repos/$REPO/environments/pypi" --input - <<JSON
{
  "reviewers": [{ "type": "User", "id": $(gh api user --jq .id) }],
  "deployment_branch_policy": { "protected_branches": false, "custom_branch_policies": true }
}
JSON
gh api --silent -X POST "repos/$REPO/environments/pypi/deployment-branch-policies" \
    -f name='v*' -f type=tag || echo "  (tag rule already there)"

# Create the ruleset, or update the one with the same name.
ruleset() {
    local id
    id=$(gh api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$1\") | .id")
    if [ -n "$id" ]; then
        gh api --silent -X PUT "repos/$REPO/rulesets/$id" --input -
    else
        gh api --silent -X POST "repos/$REPO/rulesets" --input -
    fi
}

echo "Ruleset main: pull requests with green checks, no force push"
ruleset main <<'JSON'
{
  "name": "main",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "required_linear_history" },
    {
      "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 0,
        "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_review_thread_resolution": true
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [
          { "context": "CI OK" },
          { "context": "Security OK" }
        ]
      }
    }
  ]
}
JSON

echo "Ruleset release-tags: a published version tag never moves"
ruleset release-tags <<'JSON'
{
  "name": "release-tags",
  "target": "tag",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["refs/tags/v*"], "exclude": [] } },
  "rules": [{ "type": "deletion" }, { "type": "non_fast_forward" }, { "type": "update" }]
}
JSON
