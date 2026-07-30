#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Setup script for generic-hotspot-skills."""

from setuptools import setup, find_packages

setup(
    name="generic-hotspot-skills",
    version="2.1.4",
    description="A generic, industry-agnostic hotspot content processing system",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    author="Generic Hotspot Skills",
    python_requires=">=3.10",
    packages=find_packages(exclude=["tests", "tests.*", "private", "private.*"]),
    install_requires=[
        "python-docx>=0.8.11",
        "PyYAML>=6.0",
    ],
    extras_require={
        "transcribe": ["faster-whisper>=1.0.0", "ffmpeg-python>=0.2.0"],
        "dev": ["pytest>=7.0", "pytest-cov"],
    },
    entry_points={
        "console_scripts": [
            "hotspot=scripts.hotspot:main",
        ],
    },
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
    ],
)
