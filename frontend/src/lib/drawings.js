// Drawings the user can give to a device that has no logo. Only the ones listed here go into the page.
import laptop from "lucide-static/icons/laptop.svg?raw";
import monitor from "lucide-static/icons/monitor.svg?raw";
import smartphone from "lucide-static/icons/smartphone.svg?raw";
import tablet from "lucide-static/icons/tablet.svg?raw";
import watch from "lucide-static/icons/watch.svg?raw";
import phone from "lucide-static/icons/phone.svg?raw";
import tv from "lucide-static/icons/tv.svg?raw";
import projector from "lucide-static/icons/projector.svg?raw";
import printer from "lucide-static/icons/printer.svg?raw";
import gamepad2 from "lucide-static/icons/gamepad-2.svg?raw";
import speaker from "lucide-static/icons/speaker.svg?raw";
import music from "lucide-static/icons/music.svg?raw";
import radio from "lucide-static/icons/radio.svg?raw";
import mic from "lucide-static/icons/mic.svg?raw";
import cctv from "lucide-static/icons/cctv.svg?raw";
import camera from "lucide-static/icons/camera.svg?raw";
import bellRing from "lucide-static/icons/bell-ring.svg?raw";
import lock from "lucide-static/icons/lock.svg?raw";
import lightbulb from "lucide-static/icons/lightbulb.svg?raw";
import plug from "lucide-static/icons/plug.svg?raw";
import zap from "lucide-static/icons/zap.svg?raw";
import sun from "lucide-static/icons/sun.svg?raw";
import batteryCharging from "lucide-static/icons/battery-charging.svg?raw";
import thermometer from "lucide-static/icons/thermometer.svg?raw";
import droplets from "lucide-static/icons/droplets.svg?raw";
import heater from "lucide-static/icons/heater.svg?raw";
import airVent from "lucide-static/icons/air-vent.svg?raw";
import fan from "lucide-static/icons/fan.svg?raw";
import blinds from "lucide-static/icons/blinds.svg?raw";
import washingMachine from "lucide-static/icons/washing-machine.svg?raw";
import refrigerator from "lucide-static/icons/refrigerator.svg?raw";
import microwave from "lucide-static/icons/microwave.svg?raw";
import coffee from "lucide-static/icons/coffee.svg?raw";
import bot from "lucide-static/icons/bot.svg?raw";
import scale from "lucide-static/icons/scale.svg?raw";
import car from "lucide-static/icons/car.svg?raw";
import dog from "lucide-static/icons/dog.svg?raw";
import house from "lucide-static/icons/house.svg?raw";
import hardDrive from "lucide-static/icons/hard-drive.svg?raw";
import cpu from "lucide-static/icons/cpu.svg?raw";
import database from "lucide-static/icons/database.svg?raw";
import container from "lucide-static/icons/container.svg?raw";
import box from "lucide-static/icons/box.svg?raw";
import terminal from "lucide-static/icons/terminal.svg?raw";
import cloud from "lucide-static/icons/cloud.svg?raw";
import globe from "lucide-static/icons/globe.svg?raw";
import shield from "lucide-static/icons/shield.svg?raw";
import { svgData } from "./svg.js";

const body = (svg) => svg.slice(svg.indexOf(">", svg.indexOf("<svg")) + 1, svg.lastIndexOf("</svg>")).trim();

// Key (stored as "generic:<key>": do not rename), label, other words that find it, drawing.
export const DRAWINGS = [
  ["laptop", "Portátil", "laptop", laptop],
  ["monitor", "Ordenador", "pc sobremesa pantalla monitor", monitor],
  ["smartphone", "Móvil", "telefono movil", smartphone],
  ["tablet", "Tableta", "tablet ipad", tablet],
  ["watch", "Reloj", "smartwatch", watch],
  ["phone", "Teléfono fijo", "telefono voip", phone],
  ["tv", "Televisor", "tele tv", tv],
  ["projector", "Proyector", "", projector],
  ["printer", "Impresora", "", printer],
  ["gamepad-2", "Consola", "videojuegos juego", gamepad2],
  ["speaker", "Altavoz", "sonido", speaker],
  ["music", "Música", "audio", music],
  ["radio", "Radio", "", radio],
  ["mic", "Asistente de voz", "microfono", mic],
  ["cctv", "Cámara de vigilancia", "camara seguridad", cctv],
  ["camera", "Cámara de fotos", "camara", camera],
  ["bell-ring", "Timbre", "videoportero", bellRing],
  ["lock", "Cerradura", "alarma", lock],
  ["lightbulb", "Bombilla", "luz lampara", lightbulb],
  ["plug", "Enchufe", "", plug],
  ["zap", "Energía", "electricidad contador cargador", zap],
  ["sun", "Placas solares", "inversor solar", sun],
  ["battery-charging", "Batería", "sai ups", batteryCharging],
  ["thermometer", "Termómetro", "temperatura sensor", thermometer],
  ["droplets", "Agua", "riego humedad", droplets],
  ["heater", "Calefacción", "caldera radiador", heater],
  ["air-vent", "Aire acondicionado", "clima", airVent],
  ["fan", "Ventilador", "", fan],
  ["blinds", "Persiana", "estor cortina", blinds],
  ["washing-machine", "Lavadora", "secadora lavavajillas", washingMachine],
  ["refrigerator", "Nevera", "frigorifico", refrigerator],
  ["microwave", "Microondas", "horno cocina", microwave],
  ["coffee", "Cafetera", "", coffee],
  ["bot", "Robot", "aspirador roomba", bot],
  ["scale", "Báscula", "balanza", scale],
  ["car", "Coche", "vehiculo", car],
  ["dog", "Mascota", "perro gato", dog],
  ["house", "Casa", "domotica hogar", house],
  ["hard-drive", "Disco", "almacenamiento backup", hardDrive],
  ["cpu", "Placa", "chip esp arduino", cpu],
  ["database", "Base de datos", "", database],
  ["container", "Contenedor", "docker", container],
  ["box", "Máquina virtual", "caja vm lxc", box],
  ["terminal", "Consola de comandos", "terminal linux", terminal],
  ["cloud", "Nube", "", cloud],
  ["globe", "Internet", "web", globe],
  ["shield", "Seguridad", "firewall vpn", shield],
].map(([key, label, words, svg]) => ({ key, label, words, src: svgData(body(svg), "#475569") }));
