# AML Chatbot Revamp - Implementation Steps

## ✅ Step 1: Update `chatbot.py`
- [ ] Add AML-specific `fallback_response()` with keyword-based local replies
- [ ] Add `build_conversation_prompt()` for context-aware prompts
- [ ] Add OpenAI API support alongside Gemini (dual-mode)
- [ ] Add `load_history()` and `save_history()` for JSON persistence
- [ ] Update `get_gemini_response()` to fallback when API unavailable

## ✅ Step 2: Revamp `dashboard.py` tab8 ("AML Assistant")
- [ ] Enhanced header with Clear Chat & Export buttons
- [ ] Welcome message on first visit
- [ ] Colored chat bubbles (user right/assistant left)
- [ ] Loading/thinking indicator
- [ ] Fallback integration
- [ ] Chat history persistence (save/load from JSON)
- [ ] Enter key binding for sending messages

## ✅ Step 3: Update `style.css`
- [ ] New CSS for enhanced chatbot styling (bubbles, buttons, export)
- [ ] Clear/Export button styling

## ✅ Step 4: Verify
- [ ] Run streamlit app and test
</｜DSML｜parameter>
</create_file>
