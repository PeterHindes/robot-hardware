package com.robothardware.nanohub.ui.main

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.robothardware.nanohub.usb.NanoHubController
import com.robothardware.nanohub.usb.NanoHubState
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlin.math.roundToInt

enum class DriveDirection {
  FORWARD,
  BACKWARD,
  LEFT,
  RIGHT
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun RobotDriveControls(
  state: NanoHubState,
  controller: NanoHubController,
  compact: Boolean,
  modifier: Modifier = Modifier
) {
  var activeDir by remember { mutableStateOf<DriveDirection?>(null) }
  var hasDriven by remember { mutableStateOf(false) }
  var pollMsFloat by remember { mutableFloatStateOf(250f) }
  var driveSpeedFloat by remember { mutableFloatStateOf(200f) }
  var turnSpeedFloat by remember { mutableFloatStateOf(180f) }

  val pollMs = pollMsFloat.roundToInt().coerceIn(50, 1000)
  val driveSpeed = driveSpeedFloat.roundToInt().coerceIn(60, 255)
  val turnSpeed = turnSpeedFloat.roundToInt().coerceIn(60, 255)
  val watchdogTtlMs = (pollMs * 2.5f).toInt().coerceIn(350, 5000)

  LaunchedEffect(activeDir, driveSpeed, turnSpeed, pollMs) {
    val dir = activeDir
    if (dir != null) {
      hasDriven = true
      val (m1, m2) = when (dir) {
        DriveDirection.FORWARD -> driveSpeed to driveSpeed
        DriveDirection.BACKWARD -> -driveSpeed to -driveSpeed
        DriveDirection.LEFT -> -turnSpeed to turnSpeed
        DriveDirection.RIGHT -> turnSpeed to -turnSpeed
      }
      while (isActive) {
        controller.sendCommand("DRIVE $m1 $m2 $watchdogTtlMs")
        delay(pollMs.toLong())
      }
    } else if (hasDriven) {
      controller.sendCommand("STOP")
    }
  }

  DisposableEffect(Unit) {
    onDispose {
      if (activeDir != null) {
        controller.sendCommand("STOP")
      }
    }
  }

  val actionLabel = activeDir?.name ?: "STOP"
  val btnHeight = if (compact) 50.dp else 62.dp

  Column(
    modifier = modifier.fillMaxWidth(),
    verticalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 10.dp)
  ) {
    Row(
      modifier = Modifier.fillMaxWidth(),
      horizontalArrangement = Arrangement.SpaceBetween,
      verticalAlignment = Alignment.CenterVertically
    ) {
      Text(
        text = "Drive: $actionLabel",
        style = if (compact) MaterialTheme.typography.labelLarge else MaterialTheme.typography.titleSmall,
        fontWeight = FontWeight.Bold,
        color = if (activeDir != null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface
      )
      Text(
        text = "M1: ${state.telemetry.m1} | M2: ${state.telemetry.m2}" +
          if (state.isConnected) "" else " (USB disconnected)",
        style = MaterialTheme.typography.labelMedium,
        color = if (state.isConnected) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error
      )
    }

    // Row 1: Forward
    Row(
      modifier = Modifier.fillMaxWidth(),
      horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
      Spacer(modifier = Modifier.weight(1f))
      HoldDriveButton(
        arrow = "▲",
        label = "Forward",
        active = activeDir == DriveDirection.FORWARD,
        height = btnHeight,
        modifier = Modifier.weight(1f),
        onHoldChanged = { held ->
          if (held) activeDir = DriveDirection.FORWARD
          else if (activeDir == DriveDirection.FORWARD) activeDir = null
        }
      )
      Spacer(modifier = Modifier.weight(1f))
    }

    // Row 2: Left, Stop, Right
    Row(
      modifier = Modifier.fillMaxWidth(),
      horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
      HoldDriveButton(
        arrow = "◀",
        label = "Left",
        active = activeDir == DriveDirection.LEFT,
        height = btnHeight,
        modifier = Modifier.weight(1f),
        onHoldChanged = { held ->
          if (held) activeDir = DriveDirection.LEFT
          else if (activeDir == DriveDirection.LEFT) activeDir = null
        }
      )
      Surface(
        onClick = {
          activeDir = null
          controller.sendCommand("STOP")
        },
        shape = RoundedCornerShape(12.dp),
        color = Color(0xFFC62828),
        contentColor = Color.White,
        modifier = Modifier
          .weight(1f)
          .height(btnHeight)
      ) {
        Column(
          horizontalAlignment = Alignment.CenterHorizontally,
          verticalArrangement = Arrangement.Center
        ) {
          Text("■", fontSize = if (compact) 16.sp else 18.sp, fontWeight = FontWeight.Bold)
          Text("STOP", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
        }
      }
      HoldDriveButton(
        arrow = "▶",
        label = "Right",
        active = activeDir == DriveDirection.RIGHT,
        height = btnHeight,
        modifier = Modifier.weight(1f),
        onHoldChanged = { held ->
          if (held) activeDir = DriveDirection.RIGHT
          else if (activeDir == DriveDirection.RIGHT) activeDir = null
        }
      )
    }

    // Row 3: Backward
    Row(
      modifier = Modifier.fillMaxWidth(),
      horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
      Spacer(modifier = Modifier.weight(1f))
      HoldDriveButton(
        arrow = "▼",
        label = "Back",
        active = activeDir == DriveDirection.BACKWARD,
        height = btnHeight,
        modifier = Modifier.weight(1f),
        onHoldChanged = { held ->
          if (held) activeDir = DriveDirection.BACKWARD
          else if (activeDir == DriveDirection.BACKWARD) activeDir = null
        }
      )
      Spacer(modifier = Modifier.weight(1f))
    }

    if (!compact) {
      // Poll Interval Slider
      Column {
        Row(
          modifier = Modifier.fillMaxWidth(),
          horizontalArrangement = Arrangement.SpaceBetween
        ) {
          Text("Poll Interval", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
          Text(
            text = "${"%.2f".format(pollMs / 1000f)} s ($pollMs ms) · TTL $watchdogTtlMs ms",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
          )
        }
        Slider(
          value = pollMsFloat,
          onValueChange = { pollMsFloat = (it / 50f).roundToInt() * 50f },
          valueRange = 50f..1000f
        )
      }

      // Drive Speed Slider
      Column {
        Row(
          modifier = Modifier.fillMaxWidth(),
          horizontalArrangement = Arrangement.SpaceBetween
        ) {
          Text("Drive Speed (PWM)", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
          Text("$driveSpeed", style = MaterialTheme.typography.bodySmall)
        }
        Slider(
          value = driveSpeedFloat,
          onValueChange = { driveSpeedFloat = (it / 5f).roundToInt() * 5f },
          valueRange = 60f..255f
        )
      }

      // Turn Speed Slider
      Column {
        Row(
          modifier = Modifier.fillMaxWidth(),
          horizontalArrangement = Arrangement.SpaceBetween
        ) {
          Text("Turn Speed (PWM)", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
          Text("$turnSpeed", style = MaterialTheme.typography.bodySmall)
        }
        Slider(
          value = turnSpeedFloat,
          onValueChange = { turnSpeedFloat = (it / 5f).roundToInt() * 5f },
          valueRange = 60f..255f
        )
      }

      Text(
        text = "Single-Motor 1s Test Pulses:",
        style = MaterialTheme.typography.labelMedium,
        fontWeight = FontWeight.Bold
      )
      FlowRow(
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
      ) {
        OutlinedButton(onClick = { controller.sendCommand("DRIVE 200 0 1000") }) { Text("M1 +200") }
        OutlinedButton(onClick = { controller.sendCommand("DRIVE -200 0 1000") }) { Text("M1 -200") }
        OutlinedButton(onClick = { controller.sendCommand("DRIVE 0 200 1000") }) { Text("M2 +200") }
        OutlinedButton(onClick = { controller.sendCommand("DRIVE 0 -200 1000") }) { Text("M2 -200") }
      }

      val recentSerial = remember(state.logs) {
        state.logs.filter { it.contains("TX >>") || it.contains("RX <<") }.takeLast(3)
      }
      if (recentSerial.isNotEmpty()) {
        Column(
          modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(Color(0xFF14171F))
            .padding(8.dp),
          verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
          recentSerial.forEach { line ->
            Text(
              text = line,
              fontFamily = FontFamily.Monospace,
              fontSize = 11.sp,
              color = if (line.contains("TX >>")) Color(0xFF82B1FF) else Color(0xFFE0E0E0)
            )
          }
        }
      }
    }
  }
}

@Composable
private fun HoldDriveButton(
  arrow: String,
  label: String,
  active: Boolean,
  height: androidx.compose.ui.unit.Dp,
  modifier: Modifier = Modifier,
  onHoldChanged: (Boolean) -> Unit
) {
  Surface(
    shape = RoundedCornerShape(12.dp),
    color = if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHighest,
    contentColor = if (active) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface,
    border = BorderStroke(
      1.dp,
      if (active) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant
    ),
    modifier = modifier
      .height(height)
      .pointerInput(label) {
        awaitEachGesture {
          val down = awaitFirstDown(requireUnconsumed = false)
          down.consume()
          onHoldChanged(true)
          try {
            waitForUpOrCancellation()
          } finally {
            onHoldChanged(false)
          }
        }
      }
  ) {
    Box(contentAlignment = Alignment.Center) {
      Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(arrow, fontSize = 18.sp, fontWeight = FontWeight.Bold)
        Text(label, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold)
      }
    }
  }
}
