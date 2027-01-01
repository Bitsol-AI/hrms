module.exports = {
	parserPreset: "conventional-changelog-conventionalcommits",
	// titles of merge commits do not follow the convention
	ignores: [(message) => message.startsWith("Merge ")],
	rules: {
		"subject-empty": [2, "never"],
		"type-case": [2, "always", "lower-case"],
		"type-empty": [2, "never"],
		"type-enum": [
			2,
			"always",
			[
				"build",
				"chore",
				"ci",
				"docs",
				"feat",
				"fix",
				"perf",
				"refactor",
				"revert",
				"style",
				"test",
				"patch",
			],
		],
	},
};
