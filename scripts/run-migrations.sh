#!/usr/bin/env bash
# Run Alembic migrations for one image as a one-off Fargate task and gate on its exit code.
# Usage: PP_ENV=dev scripts/run-migrations.sh <image-uri>
# Needs AWS credentials (deploy role), aws CLI and jq.
set -euo pipefail

IMAGE="${1:?usage: run-migrations.sh <image-uri>}"
ENV_NAME="${PP_ENV:?PP_ENV must be set}"
STACK="PpApp-${ENV_NAME}"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

out() {
  aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

CLUSTER="$(out ClusterName)"
FAMILY="$(out MigrateTaskFamily)"
SG="$(out MigrateSecurityGroupId)"
SUBNETS="$(out PrivateSubnetIds)"
for v in CLUSTER FAMILY SG SUBNETS; do
  if [ -z "${!v}" ] || [ "${!v}" = "None" ]; then
    echo "Missing stack output for ${v} on ${STACK}" >&2
    exit 1
  fi
done

# New task definition revision = latest one with the new image.
aws ecs describe-task-definition --task-definition "$FAMILY" --query taskDefinition --output json \
  | jq --arg img "$IMAGE" '.containerDefinitions[0].image = $img
      | del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities,
            .registeredAt, .registeredBy)' > "$WORK_DIR/migrate-td.json"
TD_ARN="$(aws ecs register-task-definition --cli-input-json "file://$WORK_DIR/migrate-td.json" \
  --query taskDefinition.taskDefinitionArn --output text)"
echo "Migration task definition: $TD_ARN"

TASK_ARN="$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$TD_ARN" --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SG}],assignPublicIp=DISABLED}" \
  --query 'tasks[0].taskArn' --output text)"
if [ -z "$TASK_ARN" ] || [ "$TASK_ARN" = "None" ]; then
  echo "Migration task failed to start" >&2
  exit 1
fi
echo "Migration task: $TASK_ARN"

# The waiter gives up after ~10 minutes; retry so a slow migration is awaited (up to ~30 minutes)
# instead of failing the deploy while the task keeps running.
for attempt in 1 2 3; do
  if aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK_ARN"; then break; fi
  if [ "$attempt" = 3 ]; then
    echo "Migration task $TASK_ARN did not stop within the wait budget" >&2
    exit 1
  fi
done

TASK_ID="${TASK_ARN##*/}"
LOG_GROUP="/pp-${ENV_NAME}/api"
LOG_STREAM="migrate/migrate/${TASK_ID}"
echo "Log stream: ${LOG_GROUP} ${LOG_STREAM}"
# Printing logs is best effort (the stream can lag or be missing); the exit code below gates the deploy.
aws logs get-log-events --log-group-name "$LOG_GROUP" --log-stream-name "$LOG_STREAM" \
  --query 'events[].message' --output text || echo "(no migration logs found)"

EXIT_CODE="$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
  --query "tasks[0].containers[?name=='migrate'] | [0].exitCode" --output text)"
if [ -z "$EXIT_CODE" ] || [ "$EXIT_CODE" = "None" ]; then
  REASON="$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK_ARN" \
    --query 'tasks[0].stoppedReason' --output text || true)"
  echo "Migration task has no container exit code (stopped reason: ${REASON:-unknown})" >&2
  exit 1
fi
if [ "$EXIT_CODE" != "0" ]; then
  echo "Migration failed with exit code ${EXIT_CODE}" >&2
  exit 1
fi
echo "Migrations applied."
