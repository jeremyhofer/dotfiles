#!/bin/sh
# Every stand-in of tests/stand_in.py is a link to this file: the body is in the file beside the
# name it was called by, and runs in this process.
. "$0.body"
