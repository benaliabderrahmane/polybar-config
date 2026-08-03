#!/usr/bin/env bash
# Running container count -- useful when ADE/colcon dev containers are up.
n=$(docker ps -q 2>/dev/null | wc -l)

if [ "$n" -gt 0 ]; then
    echo "%{F#8ABEB7}DOCKER%{F-} $n"
else
    echo "%{F#707880}DOCKER 0%{F-}"
fi
