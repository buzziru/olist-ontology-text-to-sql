#!/bin/bash
git clone -q --depth 1 https://github.com/buzziru/olist-ontology-text-to-sql /opt/text-to-sql &&
  bash /opt/text-to-sql/.claude/cloud/prepare.sh
exit 0
