/** Те саме вимірювання, але локальна мережа створює блок раз на 12 секунд, як Sepolia. */
process.env.BLOCK_TIME = "12";
void import("./latency");
