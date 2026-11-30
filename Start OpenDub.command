#!/bin/zsh
cd -- "${0:A:h}"
if [[ ! -x .web-venv/bin/python ]]; then
  print 'The web environment is missing. Run: bash scripts/setup.sh'
  read '?Press Enter to close.'
  exit 1
fi
.web-venv/bin/python scripts/local_service.py start --open
if [[ $? -ne 0 ]]; then
  read '?Press Enter to close.'
  exit 1
fi
