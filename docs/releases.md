# Release handbook

## Deployment window

Routine production deployments take place Monday through Thursday, from 10:00 to 15:00 Bangkok time. Post the change and its rollback plan in #releases before the deployment. Production approval comes from the release captain.

## Rollback

If error rates rise after a deployment, pause the rollout and notify the on-call engineer in #engineering-oncall. The on-call engineer decides whether to roll back to the last known good release and records that decision in the incident timeline.
