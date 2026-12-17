#!/bin/sh
# Runs once, when the database volume is created. Besides the main database ClaimDesk needs one for
# pytest and one for the kit's practice checker: both wipe their data, so they never share the main one.
set -e
for db in claimdesk_test claimdesk_practice; do
  createdb --username "$POSTGRES_USER" --owner "$POSTGRES_USER" "$db"
done
