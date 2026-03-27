"""Setup configuration for API Maker."""

from setuptools import setup, find_packages

setup(
    name="api-maker",
    version="0.1.0",
    description="Reverse engineer API calls from websites",
    packages=find_packages(),
    python_requires=">=3.10",
    install_requires=[
        "playwright>=1.40.0",
        "click>=8.1.0",
        "rich>=13.0.0",
    ],
    entry_points={
        "console_scripts": [
            "api-maker=api_maker.cli:main",
        ],
    },
)
