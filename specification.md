# AI supported shoppig list
- Users can add items to the sopping list and remove them
- In a prompt users can tell an AI what they want to eat. 
    - The AI should then offer recommended items for the shopping list.
    - Users can accept these items and add them to their existing shopping list or discard them.
    - The recommendations should be recognizable as such
    - There should be a note that AI may make mistakes
- We do not plan to have multiple shopping lists
- Before they can use the app, they must authenticate first

## Frontend
- The Web App should have a valid Impressum
- The Web App should have a responsive UI

## Backend
- The items should be stored on the backend inside the Database
- users should only be able to see their own items and never those of other peoples
- users should only be able to use the backend (manage items, process prompts) after they have authenticated

## AI communication
- There must not be any direct communication between ollama and the Frontend
- All communication between the frontend and ollama must run through the backend
- The backend is the only one allowed to communicate with ollama
- The backend must check the prompt first
    - Check for prompt injection
    - Constrain the length of the prompt
- The backend must validate and parse the response of model into a consitent form
    - For example it should limit the length of the output
    - It must make sure that no arbitrary response from the model is send back to provent abuse
- The backend must allways respond with a correctly formated json even if something went wrong or the ai returned bullshit
    - There should be defined responses for error cases like invalid response, invalid prompt, timeout, etc.
- Every user must have a Rate Limit

## Configuration
- The frontend should have configuration options for:
    - The URL of the Backend
- The backend should have configuration options for:
    - The URL of the Ollama Server
    - Model to use
    - Maximum number of output tokens the model may generate
    - Option to disable thinking for thinking models
    - Option to disable authentication verification for testing and debugging

## AI kill switch
- The backend should have a configuration option to disable AI recommendations
- If the AI recommendations are disabled in the backend, the frontend should not display the ai card and just act as a normal shopping list
    - It doesn't matter that the app is still called "ai shopping list"
    - AI items that are already in the shopping list of a user should not be altered and displayed as usual

## Logging
- The Backend should log which model was used and how many tokens it burned
- The Backend should not log the prompt or response by default

## Health-Endpoint
- The backend needs a `/health` endpoint
- The response must include these metrics:
    - The latency of the AI calls
    - The token usage of the AI calls
    - The availability of the AI suggestion service
    - up to 2 additional metrics that make sense and are easy to implement

## Dashboard
- Very basic and functional UI (Nothing to fancy)
- Visualzies the metrics from the health endpoint
- Displays an alarm if a metric is bad

## Tech Stack
- keep dependecies as low as possible
### Frontend
- Sveltekit
- Typescript
- Tailwind CSS
### Backend
- Python
    - Use some kind of dependecy tracking for easy creation of venv
### Authentication
- Firebase Authentication
### DB
- Firestore
### Containerisation
- 3 Containers (Backend, Frontend, Dashboard)
- Docker
- Compose
### LLM
- Ollama
- Running on the OS, outside of Docker


## Other
- AI agents like claude must ignore the `.drawio` files 
- API Keys and secrets must never be tracked by git and should live in seprate files
- Beware of emudhra certificate incident
    - at least pip 26.2.2 or higher
    - at least uv 0.13.4 or higher 