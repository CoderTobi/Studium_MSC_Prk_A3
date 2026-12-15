# Pipeline
- GitHub Actions
- Screts must be stored in the Secret-Store of GitHub
- We will be using Git Flow, not Trunk-based Development
    - We will be using Feature Branches and PRs
    - We do not plan to fully/correctly use Git Flow
    - We won't have release or hotfix branches
    - A release is a commit on main branch that has a tag
- Only for the backend, not the frontend
## Jobs
### Linting and formatting
- Runs the linter
- Runs a Code Formatter
### Unit-Tests
- Runs the Unit Tests
- The results should then be viewable in GitHub
- Coverage threshold = 80%
### Security check
- static code analisys (E.g. Bandit, Semgrep or CodeQL)
- Secret-Scanning (E.g. gitleaks) 
- Vulnerability check of the dependecies (E.g. pip-audit, Dependabot)
### Build
- Builds a Container Image
- Pushed into GHCR
### Deployment
- Deployment into a Cloud Environment
- Manual approval for production (Continuous Delivery)
- Note: Since we do need Ollama for this and don't want to pay for a service where we have access to a GPU, we will not actually do this
    - Implement this as sort of "dry run"
    - So that we could theoretically deliver it but don't need a Cloud Service
### Regression test
- in `/test` we have a test script that evaluates the quality of the AI responses
- The script should be run in this job to track the quality over time
- This job should be triggered manually
- Note: Since we won't actually deploy the backend with Ollama in the Cloud, we can not really do this..
    - Implement this as sort of "dry run" like `Deployment`