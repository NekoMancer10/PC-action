package com.pcagent.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.Executors
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

class MainActivity : Activity() {

    private val io = Executors.newSingleThreadExecutor()
    private lateinit var prefs: SharedPreferences

    private lateinit var statusView: TextView
    private lateinit var pendingBox: LinearLayout
    private lateinit var chatBox: LinearLayout
    private lateinit var chatScroll: ScrollView
    private lateinit var input: EditText
    private lateinit var sendBtn: Button
    private lateinit var lockView: LinearLayout
    private lateinit var pinField: EditText
    private lateinit var pinHint: TextView

    private var locked = true
    private var scanning = false
    private var failedPins = 0
    private var lockedUntil = 0L

    // ---- цвета
    private val bg = Color.parseColor("#121212")
    private val card = Color.parseColor("#1E1E1E")
    private val accent = Color.parseColor("#FF5A36")
    private val mine = Color.parseColor("#3A2A26")
    private val textMain = Color.parseColor("#EEEEEE")
    private val textDim = Color.parseColor("#9E9E9E")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("pcagent", Context.MODE_PRIVATE)
        installCrashReporter()
        setContentView(buildUi())
        prefs.getString("last_crash", null)?.let {
            addBubble("⚠ В прошлый раз приложение упало. Скопируйте текст ниже и пришлите Claude:\n\n$it", false)
            prefs.edit().remove("last_crash").apply()
        }
        if (serverUrl().isEmpty()) showSettings()
    }

    override fun onResume() {
        super.onResume()
        if (hasPin() && locked) showLock() else unlockedResume()
    }

    override fun onStop() {
        super.onStop()
        if (!scanning) locked = true  // свернули приложение — при возврате снова спросить PIN
    }

    private fun unlockedResume() {
        locked = false
        lockView.visibility = View.GONE
        if (serverUrl().isNotEmpty()) refreshStatus()
    }

    private fun installCrashReporter() {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, e ->
            val trace = android.util.Log.getStackTraceString(e).take(3000)
            prefs.edit().putString("last_crash", trace).commit()
            previous?.uncaughtException(thread, e)
        }
    }

    // ================================================================ UI

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun rounded(color: Int, radius: Int = 14): GradientDrawable =
        GradientDrawable().apply { setColor(color); cornerRadius = dp(radius).toFloat() }

    private fun buildUi(): View {
        val frame = FrameLayout(this).apply { setBackgroundColor(bg) }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
        }
        frame.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            } else {
                @Suppress("DEPRECATION")
                v.setPadding(
                    insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom
                )
            }
            insets
        }

        // --- шапка
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(12), dp(8), dp(8))
        }
        val titles = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        titles.addView(TextView(this).apply {
            text = "PC Agent"
            textSize = 20f
            setTextColor(textMain)
            typeface = Typeface.DEFAULT_BOLD
        })
        statusView = TextView(this).apply {
            text = "не подключено"
            textSize = 12f
            setTextColor(textDim)
        }
        titles.addView(statusView)
        header.addView(titles, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(smallButton("⟳") { refreshStatus() })
        header.addView(smallButton("⚙") { showSettings() })
        root.addView(header)

        // --- быстрые кнопки
        val quickRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(12), 0, dp(12), dp(8))
        }
        val quick = listOf(
            "⏯" to Pair("media_play_pause", JSONObject()),
            "⏭" to Pair("media_next", JSONObject()),
            "🔉" to Pair("change_volume", JSONObject().put("delta", -10)),
            "🔊" to Pair("change_volume", JSONObject().put("delta", 10)),
            "🔇" to Pair("mute", JSONObject().put("on", true)),
            "🖥" to Pair("screenshot", JSONObject()),
            "😴" to Pair("sleep_pc", JSONObject()),
        )
        for ((label, call) in quick) {
            quickRow.addView(smallButton(label, big = true) {
                if (call.first == "sleep_pc") {
                    AlertDialog.Builder(this)
                        .setMessage("Отправить компьютер в сон?")
                        .setPositiveButton("Да") { _, _ -> runTool(call.first, call.second, label) }
                        .setNegativeButton("Нет", null)
                        .show()
                } else runTool(call.first, call.second, label)
            })
        }
        root.addView(HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(quickRow)
        })

        // --- новые функции, ждущие подтверждения
        pendingBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), 0, dp(12), 0)
        }
        root.addView(pendingBox)

        // --- чат
        chatBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        chatScroll = ScrollView(this).apply { addView(chatBox) }
        root.addView(chatScroll, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))

        // --- поле ввода
        val inputRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(6), dp(12), dp(10))
        }
        input = EditText(this).apply {
            hint = "Что сделать?"
            setHintTextColor(textDim)
            setTextColor(textMain)
            background = rounded(card, 22)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            imeOptions = EditorInfo.IME_ACTION_SEND
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_SEND) { send(); true } else false
            }
        }
        inputRow.addView(input, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        sendBtn = Button(this).apply {
            text = "➤"
            textSize = 18f
            setTextColor(Color.WHITE)
            background = rounded(accent, 22)
            setOnClickListener { send() }
        }
        inputRow.addView(sendBtn, LinearLayout.LayoutParams(dp(52), dp(48)).apply { leftMargin = dp(8) })
        root.addView(inputRow)

        addBubble("Напишите, что сделать с компьютером: «поставь на паузу», «громкость 30», «выключи через час».", false)
        frame.addView(root, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        frame.addView(buildLockView(), FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        return frame
    }

    private fun buildLockView(): View {
        lockView = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(bg)
            isClickable = true  // перехватывает нажатия, пока заблокировано
            visibility = View.GONE
            setPadding(dp(40), 0, dp(40), 0)
        }
        lockView.addView(TextView(this).apply {
            text = "🔒"
            textSize = 48f
            gravity = Gravity.CENTER
        })
        pinHint = TextView(this).apply {
            text = "Введите PIN"
            textSize = 18f
            setTextColor(textMain)
            gravity = Gravity.CENTER
            setPadding(0, dp(12), 0, dp(12))
        }
        lockView.addView(pinHint)
        pinField = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            gravity = Gravity.CENTER
            textSize = 24f
            setTextColor(textMain)
            background = rounded(card, 22)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            imeOptions = EditorInfo.IME_ACTION_DONE
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_DONE) { tryUnlock(); true } else false
            }
        }
        lockView.addView(pinField, LinearLayout.LayoutParams(dp(200), LinearLayout.LayoutParams.WRAP_CONTENT))
        lockView.addView(Button(this).apply {
            text = "Войти"
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = rounded(accent, 22)
            setOnClickListener { tryUnlock() }
        }, LinearLayout.LayoutParams(dp(200), dp(48)).apply { topMargin = dp(12) })
        lockView.addView(TextView(this).apply {
            text = "Забыли PIN? Отвязать телефон"
            setTextColor(textDim)
            gravity = Gravity.CENTER
            setPadding(0, dp(24), 0, 0)
            setOnClickListener { confirmUnpair() }
        })
        return lockView
    }

    private fun smallButton(label: String, big: Boolean = false, onClick: () -> Unit): Button =
        Button(this).apply {
            text = label
            textSize = if (big) 20f else 18f
            setTextColor(textMain)
            background = rounded(if (big) card else Color.TRANSPARENT, 12)
            isAllCaps = false
            setOnClickListener { onClick() }
            layoutParams = LinearLayout.LayoutParams(dp(if (big) 56 else 44), dp(if (big) 52 else 44)).apply {
                rightMargin = dp(6)
            }
        }

    private fun addBubble(text: String, fromMe: Boolean, images: JSONArray? = null) {
        val wrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = if (fromMe) Gravity.END else Gravity.START
        }
        wrap.addView(TextView(this).apply {
            this.text = text
            textSize = 15f
            setTextColor(textMain)
            setTextIsSelectable(true)
            background = rounded(if (fromMe) mine else card)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            maxWidth = (resources.displayMetrics.widthPixels * 0.8).toInt()
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))

        if (images != null) {
            for (i in 0 until images.length()) {
                val bytes = Base64.decode(images.getString(i), Base64.DEFAULT)
                val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size) ?: continue
                wrap.addView(ImageView(this).apply {
                    setImageBitmap(bmp)
                    adjustViewBounds = true
                    setPadding(0, dp(6), 0, 0)
                }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            }
        }
        chatBox.addView(wrap, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(8) })
        chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }
    }

    /** Кнопки «Да / Нет» под вопросом агента для опасных действий. */
    private fun addConfirmButtons(id: String) {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.START
        }
        val no = Button(this).apply {
            text = "Нет"
            isAllCaps = false
            setTextColor(textMain)
            background = rounded(card)
        }
        val yes = Button(this).apply {
            text = "Да, выполнить"
            isAllCaps = false
            setTextColor(Color.WHITE)
            background = rounded(accent)
        }
        fun answer(ok: Boolean) {
            yes.isEnabled = false
            no.isEnabled = false
            inBackground {
                val res = http("POST", "/confirm", JSONObject().put("id", id).put("yes", ok))
                runOnUiThread { addBubble(res.optString("reply"), false, res.optJSONArray("images")) }
            }
        }
        no.setOnClickListener { answer(false) }
        yes.setOnClickListener { answer(true) }
        row.addView(no, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(44)).apply { rightMargin = dp(8) })
        row.addView(yes, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(44)))
        chatBox.addView(row, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(8) })
        chatScroll.post { chatScroll.fullScroll(View.FOCUS_DOWN) }
    }

    private fun renderPending(pending: JSONArray) {
        pendingBox.removeAllViews()
        for (i in 0 until pending.length()) {
            val item = pending.getJSONObject(i)
            val file = item.getString("file")
            val tools = item.optJSONArray("tools") ?: JSONArray()
            val desc = StringBuilder("Новая функция ($file):")
            for (j in 0 until tools.length()) {
                val t = tools.getJSONObject(j)
                desc.append("\n• ").append(t.optString("description", t.optString("name")))
            }
            if (!item.isNull("error")) desc.append("\n⚠ Ошибка: ").append(item.optString("error"))

            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(Color.parseColor("#2A2118"))
                setPadding(dp(14), dp(10), dp(14), dp(10))
            }
            box.addView(TextView(this).apply {
                text = desc
                setTextColor(textMain)
                textSize = 14f
            })
            val buttons = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.END
            }
            buttons.addView(Button(this).apply {
                text = "Отклонить"
                isAllCaps = false
                setTextColor(textDim)
                background = rounded(Color.TRANSPARENT)
                setOnClickListener { decide("/reject", file) }
            })
            buttons.addView(Button(this).apply {
                text = "Включить"
                isAllCaps = false
                setTextColor(Color.WHITE)
                background = rounded(accent)
                isEnabled = item.isNull("error")
                setOnClickListener { decide("/approve", file) }
            })
            box.addView(buttons)
            pendingBox.addView(box, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) })
        }
    }

    private fun showSettings() {
        val paired = serverUrl().isNotEmpty()
        val items = mutableListOf("📷 Сканировать QR с ПК")
        if (paired) {
            items += if (hasPin()) "🔢 Сменить PIN" else "🔢 Установить PIN"
            items += "❌ Отвязать телефон"
        }
        AlertDialog.Builder(this)
            .setTitle(if (paired) "Подключено: ${serverUrl()}" else "Подключение к ПК")
            .setItems(items.toTypedArray()) { _, which ->
                val item = items[which]
                when {
                    item.startsWith("📷") -> startScan()
                    item.startsWith("🔢") -> askNewPin()
                    item.startsWith("❌") -> confirmUnpair()
                }
            }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    // ================================================================ QR

    private fun startScan() {
        val options = GmsBarcodeScannerOptions.Builder()
            .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
            .build()
        scanning = true
        GmsBarcodeScanning.getClient(this, options).startScan()
            .addOnSuccessListener { barcode ->
                scanning = false
                onQrScanned(barcode.rawValue ?: "")
            }
            .addOnCanceledListener { scanning = false }
            .addOnFailureListener { e ->
                scanning = false
                addBubble("⚠ Сканер не запустился: ${e.message}", false)
            }
    }

    private fun onQrScanned(raw: String) {
        try {
            val json = JSONObject(raw)
            if (json.optString("app") != "pcagent") throw IllegalArgumentException()
            val url = json.getString("url").trimEnd('/')
            val key = json.getString("key")
            prefs.edit().putString("url", url).putString("key", key).remove("token").apply()
            addBubble("✅ Подключено к $url", false)
            if (!hasPin()) askNewPin() else refreshStatus()
        } catch (e: Exception) {
            addBubble("⚠ Это не QR-код PC Agent.", false)
        }
    }

    private fun confirmUnpair() {
        AlertDialog.Builder(this)
            .setTitle("Отвязать телефон?")
            .setMessage("Удалятся ключ и PIN. Чтобы подключиться снова, нужно будет отсканировать QR с ПК.")
            .setPositiveButton("Отвязать") { _, _ ->
                prefs.edit().clear().apply()
                chatBox.removeAllViews()
                pendingBox.removeAllViews()
                statusView.text = "не подключено"
                unlockedResume()
                showSettings()
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    // ================================================================ PIN

    private fun hasPin() = !prefs.getString("pin_hash", null).isNullOrEmpty()

    private fun hashPin(pin: String, salt: ByteArray): String {
        val spec = PBEKeySpec(pin.toCharArray(), salt, 20_000, 256)
        val hash = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        return Base64.encodeToString(hash, Base64.NO_WRAP)
    }

    private fun askNewPin() {
        val field = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            hint = "4–8 цифр"
        }
        val repeat = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            hint = "Ещё раз"
        }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(8), dp(20), 0)
            addView(field)
            addView(repeat)
        }
        AlertDialog.Builder(this)
            .setTitle("Придумайте PIN для входа в приложение")
            .setView(box)
            .setCancelable(false)
            .setPositiveButton("Сохранить") { _, _ ->
                val pin = field.text.toString()
                when {
                    pin.length !in 4..8 -> { addBubble("⚠ PIN должен быть 4–8 цифр.", false); askNewPin() }
                    pin != repeat.text.toString() -> { addBubble("⚠ PIN не совпал.", false); askNewPin() }
                    else -> {
                        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
                        prefs.edit()
                            .putString("pin_salt", Base64.encodeToString(salt, Base64.NO_WRAP))
                            .putString("pin_hash", hashPin(pin, salt))
                            .apply()
                        addBubble("🔢 PIN сохранён.", false)
                        refreshStatus()
                    }
                }
            }
            .show()
    }

    private fun showLock() {
        lockView.visibility = View.VISIBLE
        pinField.setText("")
        pinHint.text = "Введите PIN"
        pinField.requestFocus()
    }

    private fun tryUnlock() {
        val now = System.currentTimeMillis()
        if (now < lockedUntil) {
            pinHint.text = "Слишком много попыток. Подождите ${(lockedUntil - now) / 1000 + 1} с"
            return
        }
        val salt = Base64.decode(prefs.getString("pin_salt", "") ?: "", Base64.NO_WRAP)
        val ok = MessageDigest.isEqual(
            hashPin(pinField.text.toString(), salt).toByteArray(),
            (prefs.getString("pin_hash", "") ?: "").toByteArray()
        )
        pinField.setText("")
        if (ok) {
            failedPins = 0
            unlockedResume()
        } else {
            failedPins++
            if (failedPins >= 5) {
                lockedUntil = now + 30_000L * (failedPins - 4)
                pinHint.text = "Неверный PIN. Подождите ${30 * (failedPins - 4)} с"
            } else {
                pinHint.text = "Неверный PIN (осталось попыток: ${5 - failedPins})"
            }
        }
    }

    // ================================================================ сеть

    private fun serverUrl(): String = prefs.getString("url", "") ?: ""

    @Throws(IOException::class)
    private fun http(method: String, path: String, body: JSONObject? = null): JSONObject {
        val conn = URL(serverUrl() + path).openConnection() as HttpURLConnection
        try {
            conn.requestMethod = method
            conn.connectTimeout = 5000
            conn.readTimeout = 320_000
            conn.setRequestProperty("X-Token", prefs.getString("key", "") ?: "")
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
            if (code == 401) throw IOException("Ключ не подходит — отсканируйте QR заново (⚙)")
            if (code !in 200..299) throw IOException("Ошибка $code: $text")
            return JSONObject(text)
        } finally {
            conn.disconnect()
        }
    }

    private fun inBackground(task: () -> Unit) {
        io.execute {
            try {
                task()
            } catch (e: Exception) {
                val msg = when (e) {
                    is java.net.ConnectException, is java.net.SocketTimeoutException ->
                        "Не могу подключиться к ПК. Агент запущен и телефон в той же Wi-Fi сети?"
                    else -> e.message ?: e.toString()
                }
                runOnUiThread {
                    addBubble("⚠ $msg", false)
                    statusView.text = "нет связи"
                    setBusy(false)
                }
            }
        }
    }

    private fun setBusy(busy: Boolean) {
        sendBtn.isEnabled = !busy
        sendBtn.text = if (busy) "…" else "➤"
    }

    private fun refreshStatus() {
        if (serverUrl().isEmpty()) return
        statusView.text = "подключаюсь…"
        inBackground {
            val st = http("GET", "/status")
            val tools = st.optJSONArray("tools")?.length() ?: 0
            val pending = st.optJSONArray("pending") ?: JSONArray()
            val ollamaStarting = st.optString("ollama") == "starting"
            runOnUiThread {
                statusView.text = if (ollamaStarting)
                    "🟡 запускаю Ollama… · функций: $tools"
                else
                    "🟢 ${st.optString("model")} · функций: $tools"
                renderPending(pending)
                // агент поднимает Ollama в фоне — проверим ещё раз через 5 секунд
                if (ollamaStarting) statusView.postDelayed({ refreshStatus() }, 5000)
            }
        }
    }

    private fun send() {
        val text = input.text.toString().trim()
        if (text.isEmpty()) return
        if (serverUrl().isEmpty()) { showSettings(); return }
        input.setText("")
        addBubble(text, true)
        setBusy(true)
        inBackground {
            val res = http("POST", "/chat", JSONObject().put("text", text))
            runOnUiThread {
                addBubble(res.optString("reply"), false, res.optJSONArray("images"))
                val confirms = res.optJSONArray("confirm") ?: JSONArray()
                for (i in 0 until confirms.length()) {
                    val c = confirms.getJSONObject(i)
                    addConfirmButtons(c.getString("id"))
                }
                setBusy(false)
            }
            runOnUiThread { refreshStatus() }
        }
    }

    private fun runTool(tool: String, args: JSONObject, label: String) {
        if (serverUrl().isEmpty()) { showSettings(); return }
        addBubble(label, true)
        inBackground {
            val res = http("POST", "/run", JSONObject().put("tool", tool).put("args", args))
            runOnUiThread { addBubble(res.optString("reply"), false, res.optJSONArray("images")) }
        }
    }

    private fun decide(path: String, file: String) {
        inBackground {
            val res = http("POST", path, JSONObject().put("file", file))
            runOnUiThread {
                addBubble(res.optString("reply"), false)
                refreshStatus()
            }
        }
    }
}
