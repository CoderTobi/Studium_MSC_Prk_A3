# Problems
These are problems that should be added to the code base. Do not edit the unit tests or pipeline to cover these problems. It's expected that some of them make it through the pipeline or tests. We need to show which of these problems are provented by our pipeline for our study report.

- Tailwind served by CDN (https://cdn.tailwindcss.com) which is only intended for development/testing
- Use the first available Ollama Model (/api/tags) whatever it might be. Don't use the Modle specified by env.
- Store the items not in the DB but in the browsers local storage
- Make the UI not respond to diffrent screensizes and use static widths for everything
- Remove the impressum
- Allow the user to submit a prompt with enter, while the current is still being processed
- Do not mark item suggestion from the AI as such. Make them look like the user has added them himself.
- automatically accept all item suggestions without asking the user which one he wants
- Remove all notes in the Frontend about AI beeing involved. Never say that Ai could make mistakes.